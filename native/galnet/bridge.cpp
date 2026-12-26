// Read-only GalNet publisher. No waiting for a reader or the companion to start.
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <winsock2.h>
#include <windows.h>
#include <x4n_core.h>
#include <x4n_events.h>
#include <x4n_log.h>
#include <x4n_settings.h>
#include <nlohmann/json.hpp>
#include "performance.h"

#include <algorithm>
#include <array>
#include <charconv>
#include <chrono>
#include <cstring>
#include <deque>
#include <map>
#include <string>
#include <string_view>
#include <vector>
#include "collection.h"
#include "resources.h"
#include "map.h"
#ifndef GALNET_TEST
#include "companion.h"
#endif

namespace {
using Json = nlohmann::json;
using Clock = std::chrono::steady_clock;
using galnet::Performance;
using galnet::debug;
Performance timings;  // Only kept while the debug setting is on.
galnet::Collection collection;
galnet::ResourceSurvey resources;
struct FactoryStats {
    double started = -1, lastDuration = 0;
    uint64_t complete = 0, rows = 0, lastRows = 0;

    void observe(std::string_view message, double now) {
        if (message == "factory|begin") {
            started = now;
            rows = 0;
        } else if (message == "factory|end") {
            if (started >= 0 && now >= started) {
                ++complete;
                lastDuration = now - started;
                lastRows = rows;
            }
            started = -1;
        } else if (started >= 0) {
            ++rows;
        }
    }
} factoryStats;
using namespace std::chrono_literals;
constexpr size_t capacity = 65536;
#ifdef GALNET_TEST
constexpr auto mappingName = L"Local\\X4Mods.GalNet.test";
#else
constexpr auto mappingName = L"Local\\X4Mods.GalNet.v1";
#endif
constexpr const char* blocs[] = {"terran", "argon", "antigone", "teladi", "paranid", "holyorder", "split", "boron", "xenon"};

HANDLE mapping = nullptr;
char* view = nullptr;
int loaded = 0, update = 0, observation = 0, mapObservation = 0, settings = 0;
bool active = false;
Clock::time_point nextPoll, nextReport;
std::string session;
std::vector<std::string> factions;
constexpr auto eventName = "galnet.observation";
constexpr size_t maxEvents = 160;
// A snapshot repeats every incident for a minute, so serialize each one only once.
struct Incident {
    double time;
    std::string text;
};
std::deque<Incident> recent;
uint64_t sequence = 0;
bool watching = false;

// Diplomacy is the most expensive reading. A complete set of rows is sent until the next one is ready.
Json rows = Json::array();
std::string standings;
double rowsTime = 0, standingsTime = -1, stillTime = -1, sentTime = -1;
Clock::time_point nextStandings, settleUntil;

// Current state, independent of the incident replay queue. A companion that
// connects after the initial scan can still recover the entire map.
std::map<std::string, std::string> sectorOwners;
std::string nextSector, ownersText;
bool ownersChanged = false;

// Also current state. A faction's plans arrive in one message and a sweep of
// the player's property is committed whole, so neither can be half read.
std::map<std::string, Json> plans, defences, scores;
std::map<std::string, std::array<int, 2>> assets, sweptAssets;
std::string outlookText, assetsText;
bool outlookReady = false, outlookChanged = false, assetsReady = false, sweeping = false;
// Extra detail travels just ahead of the hit that it describes.
std::string detailCode;
Json detail;

std::string serialize(const Json& value) { return value.dump(-1, ' ', false, Json::error_handler_t::replace); }

void noteOwner(const std::string& sector, const std::string& owner) {
    if (sector.empty() || sector.size() > 512 || sector == "Unknown Sector" || sector == "Unknown System" ||
        owner.empty() || owner.size() > 80 || owner == "unknown") return;
    auto& known = sectorOwners[sector];
    if (known == owner) return;
    known = owner;
    ownersChanged = true;
}

Json ownerPage() {
    // A normal galaxy fits in one page. Rotate larger maps so that ownership
    // cannot exhaust the shared channel or displace a burst of new incidents.
    Json page = Json::object();
    size_t budget = 12 * 1024;
    auto it = sectorOwners.lower_bound(nextSector);
    for (; it != sectorOwners.end(); ++it) {
        const auto& [sector, owner] = *it;
        const size_t cost = 6 + 2 * (sector.size() + owner.size());
        if (cost > budget) break;
        page[sector] = owner;
        budget -= cost;
    }
    nextSector = it == sectorOwners.end() ? std::string{} : it->first;
    return page;
}

const std::string& owners() {
    if (ownersChanged) {
        const bool first = nextSector.empty();
        ownersText = serialize(ownerPage());
        // Keep rotating through a galaxy that needs more than one page.
        ownersChanged = !first || !nextSector.empty();
    }
    return ownersText;
}

std::vector<std::string_view> split(std::string_view value, char mark, size_t limit) {
    std::vector<std::string_view> parts;
    while (parts.size() + 1 < limit) {
        const auto pos = value.find(mark);
        if (pos == std::string_view::npos) break;
        parts.push_back(value.substr(0, pos));
        value.remove_prefix(pos + 1);
    }
    parts.push_back(value);
    return parts;
}

// MD may write a whole number as 12, 12.0 or 1.2e+01.
bool readNumber(std::string_view text, int64_t low, int64_t high, int64_t& result) {
    double amount = 0;
    const auto end = text.data() + text.size();
    const auto parsed = std::from_chars(text.data(), end, amount);
    if (parsed.ec != std::errc{} || parsed.ptr != end || !(amount >= static_cast<double>(low) && amount <= static_cast<double>(high)))
        return false;
    result = static_cast<int64_t>(amount);
    return true;
}

bool isId(std::string_view id) { return !id.empty() && id.size() <= 80; }

void notePlans(std::string_view tail) {
    const auto parts = split(tail, '|', 65);
    if (!isId(parts[0])) return;
    Json list = Json::array();
    for (size_t i = 1; i < parts.size(); ++i) {
        const auto plan = split(parts[i], ',', 4);
        if (plan.size() != 4 || plan[3].empty()) return;
        Json entry = {{"faction", parts[0]}, {"phase", plan[0]}, {"expedition", plan[1] == "1"}, {"sector", plan[3]}};
        if (!plan[2].empty()) entry["reason"] = plan[2];
        list.push_back(std::move(entry));
    }
    if (plans.size() < 64) plans[std::string(parts[0])] = std::move(list);
}

// Ships and stations that a faction has committed against a specific invasion.
void noteDefences(std::string_view tail) {
    const auto parts = split(tail, '|', 129);
    if (!isId(parts[0])) return;
    Json list = Json::array();
    for (size_t i = 1; i < parts.size(); ++i) {
        const auto item = split(parts[i], ',', 5);
        int64_t ships = 0;
        if (item.size() != 5 || item[1].empty() || item[4].empty() || !readNumber(item[2], 0, 99999, ships)) return;
        const bool station = item[0] == "station";
        if (station ? item[3].empty() : item[0] != "fleet") return;
        // X4 splits a defence into several groups. Report one force per invader and sector.
        const Json sector = item[4], against = split(item[1], '+', 8);
        const auto known = std::find_if(list.begin(), list.end(), [&](const Json& e) {
            return !station && !e.contains("code") && e["sector"] == sector && e["against"] == against;
        });
        if (known != list.end()) {
            (*known)["ships"] = (*known)["ships"].get<int64_t>() + ships;
            continue;
        }
        Json entry = {{"faction", parts[0]}, {"sector", sector}, {"against", against}};
        if (station) entry["code"] = item[3];
        else entry["ships"] = ships;
        list.push_back(std::move(entry));
    }
    if (defences.size() < 64) defences[std::string(parts[0])] = std::move(list);
}

void noteScores(std::string_view tail) {
    const auto parts = split(tail, '|', 65);
    if (!isId(parts[0])) return;
    Json row = Json::object();
    for (size_t i = 1; i < parts.size(); ++i) {
        const auto pair = split(parts[i], ',', 2);
        int64_t score = 0;
        if (pair.size() != 2 || !isId(pair[0]) || !readNumber(pair[1], -30, 30, score)) return;
        // Only the factions on the relations panel. Others would fill the channel.
        if (std::find(factions.begin(), factions.end(), pair[0]) != factions.end()) row[std::string(pair[0])] = score;
    }
    if (std::find(factions.begin(), factions.end(), parts[0]) != factions.end()) scores[std::string(parts[0])] = std::move(row);
}

void noteAsset(std::string_view tail) {
    const auto parts = split(tail, '|', 3);
    int64_t ships = 0, stations = 0;
    if (parts.size() == 3 && !parts[2].empty() && parts[2].size() <= 512 && sweptAssets.size() < 250 &&
        readNumber(parts[0], 0, 99999, ships) && readNumber(parts[1], 0, 99999, stations))
        sweptAssets[std::string(parts[2])] = {static_cast<int>(ships), static_cast<int>(stations)};
}

void noteDetail(std::string_view tail) {
    detailCode.clear();
    const auto parts = split(tail, '|', 7);
    int64_t crew = 0, amount = 0, value = 0;
    if (parts.size() != 7 || parts[0].empty() || parts[1].empty() || !readNumber(parts[2], 0, 1000000, crew) ||
        !readNumber(parts[3], 0, 1000000000, amount) || !readNumber(parts[4], 0, 1000000000000, value)) return;
    detail = {{"purpose", parts[1]}, {"crew", crew}};
    if (amount && !parts[5].empty()) {
        detail["cargo"] = parts[5];
        detail["cargoAmount"] = amount;
        detail["cargoCredits"] = value;
    }
    if (!parts[6].empty()) detail["fleet"] = parts[6];
    detailCode = parts[0];
}

// MD may format a price in credits as a decimal or in scientific notation.
// Bound each reading before arithmetic and avoid unsigned underflow on excess deliveries.
bool readStock(std::string_view value, Json& event) {
    std::array<int64_t, 4> fields{};
    for (size_t i = 0; i < fields.size(); ++i) {
        const auto comma = value.find(',');
        if ((comma == std::string_view::npos) != (i == fields.size() - 1)) return false;
        const auto part = value.substr(0, comma);
        const auto end = part.data() + part.size();
        double amount = 0;
        const auto parsed = std::from_chars(part.data(), end, amount);
        if (parsed.ec != std::errc{} || parsed.ptr != end || !(amount >= 0 && amount < 0x1p31)
            || amount != static_cast<int64_t>(amount)) return false;
        fields[i] = static_cast<int64_t>(amount);
        if (comma != std::string_view::npos) value.remove_prefix(comma + 1);
    }
    const auto& [target, current, incoming, unitPrice] = fields;
    const auto uncovered = std::max<int64_t>(0, target - current - incoming);
    event["target"] = target;
    event["current"] = current;
    event["incoming"] = incoming;
    event["unitPrice"] = unitPrice;
    event["credits"] = uncovered * unitPrice;
    return true;
}

void queue(Json& event) {
    const double now = x4n::game()->GetCurrentGameTime();
    event["time"] = now;
    event["seq"] = ++sequence;
    if (recent.size() == maxEvents) recent.pop_front();
    recent.push_back({now, serialize(event)});
}

// MD supplies a compact record. Split only the first seven delimiters, so
// user ship names can contain punctuation. Do not retain Lua string pointers.
void recordObservation(std::string_view tail, Performance::Stage& stage) {
    if (tail.starts_with("rates|")) {
        stage = Performance::Resources;
        if (resources.enabled && resources.available)
            resources.receive(tail.substr(6), x4n::game()->GetCurrentGameTime(), collection, session);
        return;
    }
    if (tail.starts_with("factory|")) {
        stage = Performance::Factory;
        const auto time = x4n::game()->GetCurrentGameTime();
        if (debug) factoryStats.observe(tail, time);
        collection.record(session, time, tail);
        return;
    }
    if (tail.starts_with("fleet|") || tail.starts_with("census|") || tail.starts_with("sector|") ||
        tail.starts_with("priority|")) {
        stage = Performance::Census;
    } else if (tail.starts_with("launch|")) {
        stage = Performance::Launch;
    } else if (tail.starts_with("sale|")) {
        stage = Performance::Sales;
    } else if (tail.starts_with("forces|") || tail.starts_with("attack|") || tail.starts_with("defend|")) {
        stage = Performance::Outlook;
    }
    if (stage != Performance::Incidents) {
        collection.record(session, x4n::game()->GetCurrentGameTime(), tail);
        return;
    }
    if (tail == "sweep") {
        stage = Performance::Survey;
        watching = true;
        // A load can resume in the middle of a sweep. Publish only complete ones.
        if (sweeping) {
            assets = std::move(sweptAssets);
            assetsText = serialize(assets);
            assetsReady = true;
        }
        sweptAssets.clear();
        sweeping = true;
        return;
    }
    if (tail == "outlook") {
        stage = Performance::Outlook;
        outlookReady = outlookChanged = true;
        return;
    }
    // A faction's plans travel in one message, so a long front needs more room than one incident.
    const bool outlook = tail.starts_with("plans|") || tail.starts_with("defences|");
    if (tail.size() > (outlook ? 8192u : 1024u)) return;
    for (const auto& [prefix, note] : {std::pair{std::string_view("plans|"), notePlans}, {"defences|", noteDefences}, {"scores|", noteScores},
                                       {"asset|", noteAsset}, {"detail|", noteDetail}}) {
        if (tail.starts_with(prefix)) {
            if (note == noteAsset) stage = Performance::Survey;
            else if (note != noteDetail) {
                stage = Performance::Outlook;
                outlookChanged = true;
            }
            note(tail.substr(prefix.size()));
            return;
        }
    }
    if (tail.starts_with("owner|")) {
        stage = Performance::Survey;
        tail.remove_prefix(6);
        const auto pos = tail.find('|');
        if (pos != std::string_view::npos)
            noteOwner(std::string(tail.substr(pos + 1)), std::string(tail.substr(0, pos)));
        return;
    }
    std::array<std::string, 8> parts;
    for (size_t i = 0; i < 7; ++i) {
        const auto pos = tail.find('|');
        if (pos == std::string_view::npos) return;
        parts[i] = tail.substr(0, pos);
        tail.remove_prefix(pos + 1);
    }
    parts[7] = tail;
    const auto& [kind, code, asset, owner, other, value, sector, name] = parts;
    if (code.empty() || sector.empty()) return;
    if (kind == "control") {
        // The control record carries the sector macro, contest status and both faction names.
        if ((asset != "clear" && asset != "contested") || owner.empty() || other.empty() || owner == other) return;
        noteOwner(sector, other);
        // The story quotes the sector count after this transfer. Read every row again.
        nextStandings = {};
        rows.clear();
        Json event = {{"kind", kind}, {"code", code}, {"sector", sector}, {"contested", asset == "contested"},
                      {"previous", owner}, {"current", other}, {"previousName", value}, {"currentName", name}};
        queue(event);
        return;
    }
    if (kind != "hit" && kind != "loss" && kind != "shortage" && kind != "capture" && kind != "built") return;
    Json event = {{"kind", kind}, {"code", code}, {"asset", asset}, {"owner", owner},
                  {"other", other}, {"sector", sector}, {"name", name}};
    // 1.07 appends context in the asset field. Keep accepting 1.04 messages
    // while a save is initializing. User-chosen station and ship names come last.
    const auto split = asset.find(',');
    const auto type = asset.substr(0, split);
    if (split != std::string::npos) {
        auto location = asset.substr(split + 1);
        const auto flag = location.find(',');
        if (kind == "shortage") {
            if (flag == std::string::npos) return;
            const auto status = location.substr(flag + 1);
            if (status != "active" && status != "clear") return;
            location.resize(flag);
            const auto divider = name.find('|');
            if (divider == std::string::npos || divider == 0) return;
            event["name"] = name.substr(0, divider);
            event["stationName"] = name.substr(divider + 1);
            event["flagged"] = status == "active";
        } else if (flag != std::string::npos) return;
        if (location.empty() || location.size() > 80) return;
        event["sectorOwner"] = location;
    }
    if (type == "ship_s" || type == "ship_m" || type == "ship_l" || type == "ship_xl") {
        event["shipClass"] = type;
        event["asset"] = "ship";
    } else if (type == "ship" || type == "station") {
        event["asset"] = type;
    } else return;
    if (kind == "shortage") {
        if (type != "station" || !readStock(value, event)) return;
    } else {
        double amount = 0;
        const auto end = value.data() + value.size();
        const auto parsed = std::from_chars(value.data(), end, amount);
        event["credits"] = parsed.ec == std::errc{} && parsed.ptr == end && amount > 0 && amount < 0x1p53
            ? static_cast<uint64_t>(amount) : 0;
    }
    if (kind == "hit" && detailCode == code) event.update(detail);
    detailCode.clear();
    if (event.contains("sectorOwner")) noteOwner(sector, event.at("sectorOwner").get_ref<const std::string&>());
    watching = true;
    queue(event);
}

void observe(const char* message) {
    if (!active || !message) return;
    auto stage = Performance::Incidents;
    if (!debug) return recordObservation(message, stage);
    const auto begin = Clock::now();
    recordObservation(message, stage);
    timings.observe(stage, Clock::now() - begin);
}

void observeMap(const char* message) {
    if (!debug) return galnet::map::observe(message);
    const auto begin = Clock::now();
    galnet::map::observe(message);
    timings.observe(Performance::Map, Clock::now() - begin);
}

std::string copy(const char* value) { return value ? value : ""; }

void closeChannel() {
    collection.close();
    if (view) UnmapViewOfFile(view);
    if (mapping) CloseHandle(mapping);
    view = nullptr;
    mapping = nullptr;
    active = false;
}

void start() {
    closeChannel();
    timings = {};
    factoryStats = {};
    session = std::to_string(GetCurrentProcessId()) + "-" + std::to_string(GetTickCount64());
    // Each feed has its own channel and keeps working if the other cannot open.
    galnet::map::start(session);
    mapping = CreateFileMappingW(INVALID_HANDLE_VALUE, nullptr, PAGE_READWRITE, 0, capacity, mappingName);
    if (mapping) view = static_cast<char*>(MapViewOfFile(mapping, FILE_MAP_WRITE, 0, 0, capacity));
    if (!view) {
        closeChannel();
        x4n::log::error("Cannot open the local GalNet snapshot channel");
        return;
    }
    if (!collection.open()) x4n::log::error("GalNet collection channel unavailable");
    resources.reset(resources.enabled, x4n::game());
    recent.clear();
    sectorOwners.clear();
    nextSector.clear();
    plans.clear();
    defences.clear();
    scores.clear();
    assets.clear();
    sweptAssets.clear();
    detailCode.clear();
    outlookReady = outlookChanged = assetsReady = sweeping = ownersChanged = false;
    sequence = 0;
    watching = false;
    factions.clear();
    rows.clear();
    standings.clear();
    standingsTime = stillTime = sentTime = -1;
    nextStandings = {};
    const auto now = Clock::now();
    settleUntil = now + 60s;
    nextPoll = now + 2s;
    active = true;
    x4n::log::info("GalNet publisher started for session {}", session);
}

const std::string& outlook() {
    if (outlookChanged) {
        Json list = Json::array(), held = Json::array();
        for (const auto& [faction, goals] : plans)
            for (const auto& goal : goals)
                if (list.size() < 96) list.push_back(goal);
        for (const auto& [faction, items] : defences)
            for (const auto& item : items)
                if (held.size() < 64) held.push_back(item);
        outlookText = R"(,"plans":)" + serialize(list) + R"(,"defences":)" + serialize(held) +
                      R"(,"scores":)" + serialize(scores);
        outlookChanged = false;
    }
    return outlookText;
}

// Single writer. An odd revision means a write is in progress. The reader
// accepts the payload only if its revision stays unchanged and even.
void publish(Json& data) {
    // Repeat recent observations across polls. SQLite persists the high-water mark.
    const double now = data.at("time").get<double>();
    while (!recent.empty() && recent.front().time < now - 60) recent.pop_front();
    data["watching"] = watching;
    data["controlEvents"] = true;
    data["stockReadings"] = true;
    data["bridgeVersion"] = "1.16";
    data["resourceFeed"] = resources.state();
    constexpr size_t limit = capacity - 8;
    auto bytes = serialize(data);
    bytes.reserve(capacity);
    bytes.pop_back();  // Reopen the object. The other parts are already serialized.
    if (!standings.empty()) bytes.append(R"(,"factions":)").append(standings);
    if (outlookReady) bytes.append(outlook());
    if (assetsReady) bytes.append(R"(,"assets":)").append(assetsText);
    if (!sectorOwners.empty()) bytes.append(R"(,"sectorOwners":)").append(owners());
    // A busy galaxy always fills the channel, so these go in before the incidents.
    bytes.append(R"(,"collection":)").append(
        Json{{"through", collection.sequence}, {"available", collection.memory != nullptr}}.dump());
    if (debug) bytes.append(R"(,"performance":)").append(timings.report(Clock::now()).dump());
    bytes.append(R"(,"incidents":[)");
    // Leave out the oldest incidents if the channel is full.
    // Two closing brackets, with commas only between incidents.
    size_t needed = bytes.size() + 2 + (recent.empty() ? 0 : recent.size() - 1);
    for (const auto& incident : recent) needed += incident.text.size();
    while (needed > limit && !recent.empty()) {
        needed -= recent.front().text.size() + (recent.size() > 1 ? 1 : 0);
        recent.pop_front();
    }
    if (needed > limit) {
        closeChannel();
        x4n::log::error("Snapshot exceeds GalNet channel capacity");
        return;
    }
    for (const auto& incident : recent) bytes.append(incident.text).push_back(',');
    if (!recent.empty()) bytes.pop_back();
    bytes.append("]}");
    auto* revision = reinterpret_cast<volatile LONG*>(view);
    const auto length = static_cast<uint32_t>(bytes.size());
    InterlockedIncrement(revision);
    std::memcpy(view + 4, &length, 4);
    std::memcpy(view + 8, bytes.data(), length);
    InterlockedIncrement(revision);
}

void discover(X4GameFunctions* g) {
    std::vector<const char*> names(g->GetNumAllFactions(true));
    if (names.empty()) return;
    names.resize(g->GetAllFactions(names.data(), static_cast<uint32_t>(names.size()), true));
    for (auto id : blocs) {
        if (std::any_of(names.begin(), names.end(), [id](auto n) { return n && std::strcmp(n, id) == 0; }))
            factions.emplace_back(id);
    }
}

Json factionRow(X4GameFunctions* g, const std::string& id) {
    const auto from = id.c_str();
    Json row = {{"id", id}, {"sectors", g->GetNumSectorsByOwner(from)}, {"relations", Json::object()}};
    for (const auto& other : factions) {
        if (id == other) continue;
        const auto to = other.c_str();
        row["relations"][other] = g->IsFactionHostileToFaction(from, to) ? "W"
                                : g->IsFactionEnemyToFaction(from, to) ? "E"
                                : g->IsFactionAllyToFaction(from, to) ? "A" : "N";
    }
    return row;
}

Performance::Stage poll(Clock::time_point now) {
    if (now < nextPoll) return Performance::Idle;
    auto* g = x4n::game();
    if (factions.empty()) {
        discover(g);
        nextStandings = {};  // Discovery can succeed on a later poll at the same game time.
    }
    const double time = g->GetCurrentGameTime();
    // X4 can still be counting sectors at a frozen clock after a load.
    // Allow the usual ten-second checks for the first minute. After that,
    // keep publishing heartbeats with the last complete set while paused.
    if (stillTime < 0 || time <= sentTime) stillTime = time;
    const bool resumed = time > stillTime && standingsTime <= stillTime;
    const bool forced = nextStandings == Clock::time_point{};  // load or sector transfer
    const bool due = time < sentTime || (now >= nextStandings && (time != sentTime || now < settleUntil));
    // A transfer or load can start a batch while frozen. Don't combine its
    // provisional counts with rows from the running simulation.
    if (!rows.empty() && ((rowsTime <= stillTime && time > stillTime) || time < rowsTime))
        rows.clear();
    if (forced || resumed || due || !rows.empty()) {
        // At most one diplomacy row per UI frame. Never enumerate galaxy ships.
        if (rows.size() < factions.size()) {
            if (rows.empty()) rowsTime = time;
            rows.push_back(factionRow(g, factions[rows.size()]));
            return Performance::Diplomacy;
        }
        // Replace the whole set at once, so that a change on both sides is reported together.
        standings = serialize(rows);
        standingsTime = rowsTime;
        rows.clear();
        nextStandings = now + 10s;
    }
    sentTime = time;
    nextPoll = Clock::now() + 2s;
    auto self = g->GetPlayerOccupiedShipID();
    if (!self) self = g->GetPlayerObjectID();
    auto sector = self ? g->GetContextByClass(self, "sector", false) : 0;
    if (!sector || factions.empty()) return Performance::Snapshot;
    Json data = {{"schema", 1}, {"session", session}, {"time", time},
                 {"ship", copy(g->GetComponentName(self))}, {"sector", copy(g->GetComponentName(sector))},
                 {"offers", g->GetNumCurrentMissionOffers(true)}, {"mission", nullptr}};
    // The Empire menu uses the raw faction name. An unnamed organisation
    // must not fall back to the pilot's personal name.
    if (g->GetPlayerFactionName) data["playerOrganization"] = copy(g->GetPlayerFactionName(true));
    if (const auto id = g->GetActiveMissionID()) {
        const auto m = g->GetMissionIDDetails2(id);
        data["mission"] = {{"id", std::to_string(id)}, {"title", copy(m.missionName)},
                           {"body", copy(m.missionDescription).substr(0, 4096)}, {"faction", copy(m.faction)},
                           {"reward", copy(m.rewardText)}};
    }
    data["published"] = std::chrono::duration_cast<std::chrono::milliseconds>(
        std::chrono::system_clock::now().time_since_epoch()).count();
    publish(data);
    return Performance::Snapshot;
}

void sampleResources(Clock::time_point now) {
    if (sentTime < 0 || resources.started < 0 || now < resources.due) return;
    const auto begin = debug ? Clock::now() : now;
    resources.tick(begin, x4n::game(), collection, session);
    if (debug) timings.observe(Performance::Resources, Clock::now() - begin);
}

void tick() {
    if (!debug) {
        galnet::map::tick();
        if (active) {
            const auto now = Clock::now();
            sampleResources(now);
            poll(now);
        }
        return;
    }
    const auto mapBegin = Clock::now();
    galnet::map::tick();
    const auto mapEnd = Clock::now();
    if (!active) return;
    timings.observe(Performance::Map, mapEnd - mapBegin);
    sampleResources(mapEnd);
    const auto begin = Clock::now();
    const auto stage = poll(begin);
    const auto end = Clock::now();
    timings.finish(end, stage, end - begin);
    if (end >= nextReport) {
        nextReport = end + 60s;
        // Debug level only. X4Native flushes the disk after every line from info up, which can cost several frames.
        auto report = timings.report(end);
        report["resourceSurvey"] = {{"state", resources.state()}, {"complete", resources.completed},
            {"aborted", resources.aborted}, {"sampled", resources.sampled}, {"skipped", resources.skipped},
            {"lastFailure", resources.lastFailure}, {"lastSites", resources.lastSites},
            {"gameSeconds", resources.lastDuration}, {"received", resources.received},
            {"counted", resources.counted}, {"pending", resources.pending.size()},
            {"invalidSite", resources.invalid}, {"codeMismatch", resources.changed},
            {"ownerChanged", resources.transfers}, {"badRates", resources.badRates}};
        report["factorySurvey"] = {{"complete", factoryStats.complete}, {"lastRows", factoryStats.lastRows},
            {"gameSeconds", factoryStats.lastDuration}};
        x4n::log::debug("Bridge {}", report.dump());
        x4n::log::debug("Map {}", galnet::map::report().dump());
    }
}

// Settings > Extensions > GalNet News. Off for players: no timers and no extra log lines.
void setDebug(bool on) {
    if (on == debug) return;
    debug = on;
    timings = {};
    factoryStats = {};
    galnet::map::resetTimings();
    nextReport = Clock::now() + 60s;
    x4n::log::info("GalNet debug logging {}", on ? "on" : "off");
}
} // namespace

X4N_EXTENSION {
    auto* g = x4n::game();
    if (copy(x4n::version()) != X4_GAME_VERSION_LABEL || !g || !g->GetPlayerOccupiedShipID || !g->GetPlayerObjectID ||
        !g->GetContextByClass || !g->GetComponentName || !g->GetCurrentGameTime || !g->GetNumAllFactions ||
        !g->GetAllFactions || !g->GetNumSectorsByOwner || !g->IsFactionHostileToFaction || !g->IsFactionEnemyToFaction ||
        !g->IsFactionAllyToFaction || !g->GetNumCurrentMissionOffers || !g->GetActiveMissionID || !g->GetMissionIDDetails2) {
        x4n::log::error("GalNet disabled: incompatible SDK or missing game function");
        return;
    }
    update = x4n::on("on_frame_update", tick);
    if (update > 0) loaded = x4n::on("on_game_loaded", start);
    if (loaded <= 0) x4n::log::error("GalNet could not subscribe to game events");
    if (x4n::bridge_lua_event(eventName, eventName) == 0) observation = x4n::on(eventName, observe);
    if (observation <= 0) x4n::log::error("GalNet live incident bridge unavailable");
    using galnet::map::eventName;
    if (x4n::bridge_lua_event(eventName, eventName) == 0) mapObservation = x4n::on(eventName, observeMap);
    if (mapObservation <= 0) x4n::log::error("GalNet map script events unavailable");
    settings = x4n::on_setting_changed([](const X4NativeSettingChanged& info) {
        if (info.key && std::string_view(info.key) == "debug") setDebug(info.b != 0);
        if (info.key && std::string_view(info.key) == "resources" && resources.enabled != (info.b != 0)) {
            resources.enabled = info.b != 0;
            resources.cancel();
            if (active && sentTime >= 0) collection.record(session, sentTime, "resource|gap");
        }
    });
    resources.enabled = x4n::settings::get_bool("resources", true);
    setDebug(x4n::settings::get_bool("debug"));
#ifndef GALNET_TEST
    // Once per extension load, never on a frame or a save transition.
    if (loaded > 0) {
        try {
            galnet::companion::launch();
        } catch (const std::exception& e) {
            x4n::log::error("GalNet companion startup failed: {}", e.what());
        }
    }
#endif
}

X4N_SHUTDOWN {
    if (settings > 0) x4n::off(settings);
    if (mapObservation > 0) x4n::off(mapObservation);
    if (observation > 0) x4n::off(observation);
    if (update > 0) x4n::off(update);
    if (loaded > 0) x4n::off(loaded);
    closeChannel();
    galnet::map::close();
}
