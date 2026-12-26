// Publish one mock frame and one mock map survey on isolated channels for galnet/test_server.py and
// galnet/test_livemap.py.
#define GALNET_TEST
#include "bridge.cpp"
#include <iostream>

// The callbacks that the bridge subscribed, by event name.
static std::map<std::string, std::pair<X4NativeEventCallback, void*>> handlers;

void raise(const char* name, const char* line) {
    const auto& [handler, userdata] = handlers.at(name);
    handler(name, const_cast<char*>(line), userdata);
}
void emit(const char* line) { raise(eventName, line); }
void setting(const char* key, bool on) {
    X4NativeSettingChanged change{"galnet_bridge", key, X4N_SETTING_TOGGLE, on, 0, nullptr};
    const auto& [handler, userdata] = handlers.at("on_setting_changed:galnet_bridge");
    handler("", &change, userdata);
}
void emitMap(const std::string& line) { raise(galnet::map::eventName, line.c_str()); }

// Drive the rolling counters with exact durations instead of timing the host.
bool testTimings() {
    Performance p;
    const auto first = Clock::time_point{} + 100s;
    p.observe(Performance::Survey, 200us);
    p.observe(Performance::Incidents, 200us);
    p.finish(first, Performance::Diplomacy, 100us);
    p.finish(first, Performance::Snapshot, 1ms);
    p.observe(Performance::Outlook, 600us);
    p.finish(first + 1s, Performance::Snapshot, 600us);
    const auto stats = p.report(first + 1s);
    if (stats["count"] != 3 || stats["meanMs"] != 0.9 || stats["maxMs"] != 1.2 ||
        stats["overHalfMs"] != 2 || stats["overOneMs"] != 1 ||
        stats["stages"]["snapshot"]["count"] != 2 || stats["stages"]["snapshot"]["meanMs"] != 0.8)
        return false;
    for (int i = 0; i < 99; ++i) p.finish(first + 60s, Performance::Idle, 4us);
    const auto rolled = p.report(first + 60s);
    if (rolled["count"] != 100 || rolled["p99UpperMs"] != 0.005 ||
        rolled["overHalfMs"] != 1 || rolled["session"]["count"] != 102) return false;
    const auto empty = p.report(first + 120s);
    return empty["count"] == 0 && empty["meanMs"] == 0 && empty["p99UpperMs"] == 0 &&
           empty["session"]["overOneMs"] == 1 && empty["session"]["maxMs"] == 1.2;
}

uint32_t length() {
    uint32_t bytes = 0;
    std::memcpy(&bytes, view + 4, sizeof(bytes));
    return bytes;
}
Json publishedFrame() { return Json::parse(view + 8, view + 8 + length()); }

Json publishedMapMetrics() {
    namespace map = galnet::map;
    uint32_t bytes = 0;
    std::memcpy(&bytes, map::view + 4, sizeof(bytes));
    std::string_view data(map::view + map::header, bytes);
    data.remove_prefix(data.find('\n') + 1);
    return Json::parse(data.substr(0, data.find('\n')));
}

// Leaves one complete survey published. Returns 0, or the check that failed.
int testMap() {
    namespace map = galnet::map;
    const auto& own = map::sections[1];
    auto& contacts = map::sections[2];
    // The tail of a survey that began before the load is not a survey.
    emitMap("own||AAA-000|s|fight|player|sol_macro|0|0||0|Half\n");
    emitMap("own|e|");
    emitMap("nonsense");
    emitMap("unknown|be|row");
    if (own.completed >= 0) return 33;

    // One crowded section stops growing. The others are unaffected.
    emitMap("contacts|b|");
    for (int i = 0; i < 4000; ++i) emitMap("contacts||" + std::string(99, 'x') + "\n");
    emitMap("contacts|e|");
    if (!contacts.cut || contacts.ready.size() >= map::sectionLimit) return 34;
    for (auto& s : map::sections) {
        s.ready.assign(map::sectionLimit - 1, 'x');
        s.completed = 1;
    }
    map::publish(true);
    uint32_t length = 0;
    std::memcpy(&length, map::view + 4, 4);
    if (length > map::capacity - map::header || length < 5 * (map::sectionLimit - 1)) return 35;

    map::start("a new load");
    map::tick();
    if (own.completed >= 0 || contacts.cut) return 36;
    for (const char* line : {"probe|control|0", "probe|visible|22", "probe|bulk|8500"}) {
        emitMap(line);
        map::tick();
        map::tick();
    }
    for (const auto& q : map::queries) if (q.count != 1) return 37;
    map::nextPublish = {};
    emitMap("space|b|");
    emitMap("space||s|cluster_14_sector001_macro\ng|cluster_14_sector001_macro|500|-1100\n");
    emitMap("space|e|");
    emitMap("stations|b|");
    emitMap("stations||ABC-123|wharf|argon|cluster_14_sector001_macro|-250|400|ARG Wharf | East\n");
    emitMap("stations||SAT-001|satellite|player|cluster_14_sector001_macro|10|20|Satellite\nbroken|row\n");
    emitMap("stations|e|");
    emitMap("own|b|");
    emitMap("own||PLY-001|l|fight|player|cluster_14_sector001_macro|0|0||0|Behemoth\nPLY-002|s|fight|player|cluster_14_sector001_macro|5|5|PLY-001|1|Wing\n");
    emitMap("own|e|");
    emitMap("contacts|b|");
    emitMap("contacts||XEN-001|m|fight|xenon|cluster_14_sector001_macro|1.2e+02|-30||0|Xenon N\n");
    emitMap("contacts|e|");
    // An unfinished survey must not replace the last complete one.
    emitMap("contacts|b|");
    emitMap("player|be|cluster_14_sector001_macro|1|2|PLY-001|Behemoth");
    return 0;
}

// Exercise the actual native scheduler and ring with deterministic stand-ins
// for game calls. --bench-resources deliberately does not wait for stdin.
int testResources(X4GameFunctions& g, bool bench) {
    static std::array<std::string, 25> ids;
    static int calls, badOwners;
    static bool badRate;
    static double time;
    std::vector<std::string> sites;
    for (size_t i = 0; i < ids.size(); ++i) {
        ids[i] = "operator" + std::to_string(i);
    }
    for (int i = 0; i < 1591; ++i)
        sites.push_back("site|" + std::to_string(i+1) + "|AAA-001|" + ids[i/64]);
    auto fake = g;
    fake.GetCurrentGameTime = [] { return time; };
    // No faction lookup API at all. All sites must still reach the collector.
    fake.GetNumAllFactionStations = nullptr;
    fake.GetAllFactionStations = nullptr;
    fake.GetObjectIDCode = [](UniverseID id) { return id == 0x51310 ? "MNW-234" : "AAA-001"; };
    fake.IsValidComponent = fake.IsComponentOperational = [](UniverseID id) { return id != 0; };
    // Most of this galaxy lies outside the player's map. The class query
    // still identifies its stations even when the UI predicate says false.
    fake.IsStation = [](UniverseID id) { return id <= 303; };
    fake.IsComponentClass = [](UniverseID id, const char* type) {
        return (id <= 1591 || id == 0x51310) && std::string_view(type) == "station";
    };
    fake.GetOwnerDetails = [](UniverseID id) {
        if (id > 303) return FactionDetails{"", "", ""};
        return FactionDetails{id <= static_cast<uint64_t>(badOwners) ? "other" : ids[(id-1)/64].c_str(), "", ""};
    };
    fake.GetContainerWareConsumption = [](UniverseID, const char*, bool ignore) {
        ++calls;
        return ignore ? -1. : 2.;
    };
    fake.GetContainerWareProduction = [](UniverseID site, const char*, bool ignore) {
        ++calls;
        return ignore || (site == 1 && badRate) ? -1. : 3.;
    };
    galnet::ResourceSurvey survey;
    auto run = [&](bool enabled, int mismatches) {
        survey.reset(enabled, &fake);
        time = 0;
        calls = 0;
        badOwners = mismatches;
        collection.sequence = 0;
        auto wall = Clock::time_point{} + 100s;
        survey.receive("begin", time, collection, session);
        for (int i = 0; i < 1620; ++i) {
            const auto before = calls;
            for (size_t s = 2*i; s < sites.size() && s < 2*i+2; ++s)
                survey.receive(sites[s], time, collection, session);
            if (i == 795) {
                survey.receive("end|1591", time, collection, session);
                survey.receive("begin", time, collection, session);  // still draining
            }
            survey.tick(wall, &fake, collection, session);
            if (calls - before > 9) return false;
            wall += 67ms;  // 15 fps and SETA: over 600 game seconds.
            time += .402;
        }
        return true;
    };
    if (!run(false, 0) || calls || collection.sequence) return 61;
    if (!run(true, 1) || calls != 1590 * 9 || survey.skipped != 1 || survey.transfers != 1 || survey.completed != 1) return 62;
    if (!run(true, 30) || survey.aborted != 1 || survey.completed != 0) return 63;
    if (!run(true, 0) || survey.completed != 1 || collection.sequence != 27 || calls != 1591 * 9) return 64;
    auto packet = [](size_t index) {
        auto p = collection.memory + index * collection.stride;
        uint32_t len;
        std::memcpy(&len, p + 4, sizeof(len));
        return std::string(p + collection.header, len);
    };
    if (!packet(0).starts_with("resource|begin|3|") ||
        !packet(1).starts_with("resource|row|operator0|64|128.") ||
        packet(26) != "resource|end|25|1591|0") return 65;
    badRate = true;
    if (!run(true, 0) || !packet(1).starts_with("resource|row|operator0|63|126.") ||
        !packet(1).ends_with("|1") || !packet(2).ends_with("|0") ||
        packet(26) != "resource|end|25|1590|1") return 67;
    badRate = false;
    // A pause longer than the former five-minute wall limit. Equal game
    // times do not advance the queue, and the resumed sweep still completes.
    survey.reset(true, &fake);
    collection.sequence = 0;
    calls = 0;
    time = 100;
    auto send = [&](std::string_view msg) { survey.receive(msg, time, collection, session); };
    auto wall = Clock::time_point{} + 1s;
    send("site|0x51310|MNW-234|paranid");  // late attach
    send("end|1");
    if (survey.started >= 0 || collection.sequence) return 70;
    send("begin");
    send("site|0x51310|MNW-234|paranid");
    send("site|0x51310|MNW-234|paranid");  // duplicate
    send(sites[0]);
    survey.tick(wall, &fake, collection, session);
    wall += 12min;
    survey.tick(wall, &fake, collection, session);
    if (calls != 9 || survey.pending.size() != 1 || survey.aborted) return 71;
    time += 1;
    send("end|3");
    survey.tick(wall += 1s, &fake, collection, session);
    if (calls != 18 || survey.completed != 1 || survey.lastSites != 2 ||
        !packet(2).starts_with("resource|row|paranid|1|") || packet(3) != "resource|end|2|2|0") return 72;
    send("begin");
    if (survey.started >= 0) return 73;  // cadence still applies
    time += 250;
    send("begin");
    send(sites[0]);
    send("end|2");  // one lost station event
    if (survey.aborted != 1 || packet(4) != "resource|gap") return 74;
    send("begin");
    send("site|0x123G|AAA-001|operator0");
    if (survey.aborted != 2 || !survey.pending.empty()) return 75;
    send("begin");
    survey.tick(wall += 1s, &fake, collection, session);
    time += 301;
    survey.tick(wall += 301s, &fake, collection, session);
    if (survey.aborted != 3 || survey.started >= 0) return 76;
    send("begin");
    send("site|0x51310|OLD-123|paranid");
    send(sites[0]);
    send("end|2");
    survey.tick(wall += 1s, &fake, collection, session);
    time += 1;
    survey.tick(wall += 1s, &fake, collection, session);
    if (survey.changed != 1 || survey.lastSites != 1 || survey.completed != 2) return 77;
    // Exercise actual MD dispatch, including a toggle in the middle of a scan.
    resources.reset(true, &fake);
    emit("rates|begin");
    emit("rates|site|0x51310|MNW-234|paranid");
    if (resources.pending.size() != 1 || resources.pending.front().id != 0x51310) return 78;
    setting("resources", false);
    emit("rates|end|1");
    if (resources.started >= 0 || !resources.pending.empty() || resources.enabled) return 79;
    setting("resources", true);
    resources.reset(true, &g);
    if (bench) {
        for (bool enabled : {false, true}) {
            std::vector<double> elapsed;
            for (int i = 0; i < 201; ++i) {
                const auto begin = Clock::now();
                if (!run(enabled, 0)) return 66;
                elapsed.push_back(std::chrono::duration<double, std::micro>(Clock::now()-begin).count());
            }
            std::sort(elapsed.begin(), elapsed.end());
            std::cout << (enabled ? "On" : "Off") << ", 1620 simulated frames, "
                      << calls << " mocked rate calls, " << collection.sequence << " ring rows, median "
                      << elapsed[100] << " us, p99 " << elapsed[198] << " us per run\n";
        }
    }
    collection.sequence = 0;
    return 0;
}

// Run the real publication path with a synthetic clock. Count calls into X4,
// since timing a stub would say nothing about their cost on a player's PC.
int testDiplomacy(double& gameTime, int& counted, uint32_t& sectors, bool bench) {
    factions.assign(std::begin(blocs), std::end(blocs));
    const int size = static_cast<int>(factions.size());
    auto wall = Clock::now();
    auto publishAt = [&](double stamp) {
        gameTime = stamp;
        wall += 2s;
        nextPoll = {};
        const int before = counted;
        const auto revision = *reinterpret_cast<volatile LONG*>(view);
        for (int i = 0; i <= size; ++i) {
            const int previous = counted;
            if (poll(wall) == Performance::Snapshot) {
                if (*reinterpret_cast<volatile LONG*>(view) == revision) return -1;
                const auto data = publishedFrame();
                if (data.at("time") != stamp || data.at("factions").size() != factions.size()) return -1;
                return counted - before;
            }
            if (counted != previous + 1) return -1;
        }
        return -1;
    };
    // Loading into a pause can leave the first count incomplete. The value
    // changes seven seconds after load and should be visible at second 12.
    const int opening = counted;
    for (int second = 2; second <= 60; second += 2) {
        if (second == 8) sectors = 7;
        if (publishAt(100) != (second % 10 == 2 ? size : 0)) return 80;
        if (publishedFrame()["factions"][0]["sectors"] != (second < 12 ? 5 : 7)) return 93;
    }
    if (bench) std::cout << "Paused load, first minute: " << counted - opening << " faction rows\n";
    sectors = 5;
    if (publishAt(102) != size || publishedFrame()["factions"][0]["sectors"] != 5) return 94;
    const auto complete = standings;
    const int before = counted;
    for (int i = 0; i < 150; ++i)
        if (publishAt(102) < 0 || standings != complete) return 81;
    const int paused = counted - before;
    const int resume = publishAt(103);
    if (bench) std::cout << "150 paused snapshots, " << paused << " faction rows, "
                         << resume << " rows on resume\n";
    if (paused || resume != size) return 82;
    for (int i = 1; i <= 5; ++i)
        if (publishAt(103 + 2*i) != (i == 5 ? size : 0)) return 83;
    return 0;
}

int main(int argc, char** argv) {
    if (!testTimings()) return 19;
    X4GameFunctions g{};
    static bool factionsReady = true;
    g.GetNumAllFactions = [](bool) { return factionsReady ? 3u : 0u; };
    g.GetAllFactions = [](const char** result, uint32_t, bool) {
        result[0] = "argon";
        result[1] = "xenon";
        result[2] = "player";
        return 3u;
    };
    static int counted = 0;
    static uint32_t sectors = 5;
    g.GetNumSectorsByOwner = [](const char*) { ++counted; return sectors; };
    g.IsFactionHostileToFaction = [](const char*, const char*) { return true; };
    g.IsFactionAllyToFaction = g.IsFactionEnemyToFaction = [](const char*, const char*) { return false; };
    g.GetPlayerOccupiedShipID = g.GetPlayerObjectID = []() -> UniverseID { return 7; };
    g.GetPlayerFactionName = [](bool raw) { return raw ? "Orion Logistics" : "Pilot"; };
    g.GetContextByClass = [](UniverseID, const char*, bool) -> UniverseID { return 8; };
    g.GetComponentName = [](UniverseID id) { return id == 7 ? "Scout" : "Heretic's End"; };
    static double gameTime = 230;
    g.GetCurrentGameTime = [] { return gameTime; };
    g.IsValidComponent = g.IsComponentOperational = [](UniverseID id) { return id == 0x51310; };
    g.IsStation = [](UniverseID) { return false; };
    g.IsComponentClass = [](UniverseID id, const char* type) {
        return id == 0x51310 && std::string_view(type) == "station";
    };
    g.GetOwnerDetails = [](UniverseID) { return FactionDetails{"", "", ""}; };
    g.GetObjectIDCode = [](UniverseID) { return "TST-001"; };
    g.GetContainerWareConsumption = [](UniverseID, const char* ware, bool ignore) {
        if (!ignore && std::string_view(ware) == "scrapmetal") return 2250.;
        return !ignore && std::string_view(ware) == "ore" ? 38.5 : 0.;
    };
    g.GetContainerWareProduction = [](UniverseID, const char*, bool ignore) { return ignore ? 0. : 240.; };
    g.GetNumCurrentMissionOffers = [](bool) { return 2u; };
    g.GetActiveMissionID = []() -> uint64_t { return UINT64_MAX; };
    g.GetMissionIDDetails2 = [](uint64_t) {
        MissionDetails2 m{};
        m.missionName = "Meet the envoy";
        m.missionDescription = "Find the \"ambassador\".";
        m.faction = "argon";
        return m;
    };
    X4NativeAPI api{};
    api.game = &g;
    api.get_x4native_version = [] { return X4_GAME_VERSION_LABEL; };
    api.log = [](int, const char* message) { std::cerr << message << '\n'; };
    api.register_lua_bridge = [](const char* lua, const char* cpp) {
        const std::string_view name = lua;
        return name == cpp && (name == eventName || name == galnet::map::eventName) ? 0 : -1;
    };
    api.subscribe = [](const char* name, X4NativeEventCallback cb, void* data, void*) {
        handlers[name] = {cb, data};
        return static_cast<int>(handlers.size());
    };
    api.unsubscribe = [](int) {};
    api.get_setting_bool = [](const char*, int fallback, void*) { return fallback; };
    api._ext_id = "galnet_bridge";
    x4native_init(&api);
    if (!observation || !mapObservation || handlers.size() != 5) return 6;
    // Players get no timers.
    if (debug) return 41;
    emit("loss|AAA-111|ship|argon|xenon|9000000|Sol|Early");
    emitMap("own|be|before a load");
    tick();
    if (galnet::map::active || galnet::map::view || galnet::map::sections[1].completed >= 0) return 31;
    if (active || !factions.empty() || !loaded || !update) return 1;
    start();
    if (sequence || !recent.empty()) return 7;
    // Both feeds describe the same load.
    if (!galnet::map::active || session.empty() || galnet::map::session != session) return 32;
    if (!collection.memory) return 23;
    if (argc == 2 && std::string_view(argv[1]) == "--bench-diplomacy") {
        const int result = testDiplomacy(gameTime, counted, sectors, true);
        x4native_shutdown();
        return result;
    }
    const bool bench = argc == 2 && std::string_view(argv[1]) == "--bench-resources";
    if (const int failed = testResources(g, bench)) return failed;
    if (bench) {
        std::vector<double> elapsed;
        for (int i = 0; i < 201; ++i) {
            collection.sequence = 0;
            const auto begin = Clock::now();
            emit("factory|begin");
            for (int n=0; n<1269; ++n) emit("factory|AAA-000|argon|hullparts|wait|2|refinedmetals");
            emit("factory|end");
            elapsed.push_back(std::chrono::duration<double, std::micro>(Clock::now()-begin).count());
            if (collection.sequence != 1271 || sequence) return 68;
        }
        std::sort(elapsed.begin(), elapsed.end());
        std::cout << "Factory forwarding, 1271 simulated messages, median " << elapsed[100]
                  << " us, p99 " << elapsed[198] << " us per run\n";
        x4native_shutdown();
        return 0;
    }
    setting("debug", true);
    emit("factory|begin");
    emit("factory|AAA-000|argon|hullparts|wait|2|refinedmetals");
    emit("factory|end");
    if (sequence || collection.sequence != 3 || factoryStats.complete != 1 || factoryStats.lastRows != 1) return 69;
    setting("debug", false);
    collection.sequence = 0;
    for (size_t i = 0; i <= collection.slots; ++i) emit("fleet|argon|s|fight|5");
    if (collection.sequence != collection.slots + 1 || sequence || !recent.empty()) return 24;
    // More than one page, then an incident burst on the same channel.
    for (size_t i = 0; i < 600; ++i)
        emit(("owner|argon|Extended sector " + std::to_string(i)).c_str());
    if (sectorOwners.size() != 600 || sequence || !recent.empty()) return 11;
    // A reader that connects late still sees every page, on each round.
    for (int round = 0; round < 2; ++round) {
        Json combined = Json::object();
        for (int i = 0; i < 10; ++i) {
            combined.update(Json::parse(owners()));
            if (nextSector.empty()) break;
        }
        if (combined.size() != 600 || !nextSector.empty()) return 12;
    }
    for (size_t i = 0; i < maxEvents + 1; ++i)
        emit(("hit|AAA-111|ship|argon|xenon|1000|Sol|" + std::string(780, 'a')).c_str());
    if (recent.size() != maxEvents) return 8;
    Json burst = {{"time", 230.0}};
    publish(burst);
    if (!active || recent.empty() || recent.size() >= maxEvents) return 9;
    // Only what does not fit is left out, oldest first.
    const auto sent = publishedFrame().at("incidents");
    if (sent.size() != recent.size() || sent.back()["seq"] != sequence || capacity - 8 - length() > 2000) return 42;
    setting("other", true);
    if (debug) return 43;
    setting("debug", true);
    if (!debug) return 44;
    namespace map = galnet::map;
    emitMap("own|be|ship");
    map::tick();
    map::nextPublish = {};
    map::tick();
    if (!publishedMapMetrics().contains("meanMs")) return 49;
    setting("debug", false);
    if (debug) return 45;
    // A paused game supplies no more survey messages. Both switches must still reach the map.
    map::tick();
    const auto quiet = publishedMapMetrics();
    if (quiet.contains("meanMs") || quiet["sections"]["own"]["rows"] != 1) return 50;
    // A packed channel keeps the fleet cursor. The timings may replace old incidents while debugging.
    // Hold the variable-sized ownership page constant for this boundary check.
    sectorOwners.clear();
    burst["padding"] = "";
    const auto kept = recent.size();
    publish(burst);
    if (publishedFrame()["collection"] != Json{{"available", true}, {"through", collection.sequence}}) return 51;
    burst["padding"] = std::string(capacity - 8 - length(), 'x');
    publish(burst);
    if (!active || recent.size() != kept || length() != capacity - 8 || !publishedFrame().contains("collection")) return 20;
    burst["padding"].get_ref<std::string&>().push_back('x');
    publish(burst);
    if (!active || recent.size() != kept - 1 || publishedFrame()["incidents"].front()["seq"] != sent[1]["seq"]) return 53;
    // Use up what that incident left, or the timings could fit without replacing another.
    burst["padding"].get_ref<std::string&>().append(capacity - 8 - length(), 'x');
    publish(burst);
    if (recent.size() != kept - 1 || length() != capacity - 8) return 54;
    setting("debug", true);
    map::tick();
    map::nextPublish = {};
    map::tick();
    if (publishedMapMetrics()["count"] == 0 || !publishedMapMetrics().contains("meanMs")) return 52;
    publish(burst);
    const auto measured = publishedFrame();
    if (!active || !measured.contains("collection") || !measured.contains("performance") ||
        measured["incidents"].size() != recent.size() || recent.size() >= kept - 1 || recent.size() + 6 < kept) return 55;
    // A snapshot still arrives while paused. The first advancing one must
    // replace the loading counts even if the ten second timer isn't due.
    recent.clear();
    if (const int failed = testDiplomacy(gameTime, counted, sectors, false)) return failed;
    start();
    // X4 may return no factions on the first poll while loading.
    factionsReady = false;
    gameTime = 230;
    nextPoll = {};
    tick();
    if (!factions.empty() || !rows.empty()) return 90;
    factionsReady = true;
    const auto rowsRead = [&](double time) {
        gameTime = time;
        const int before = counted;
        nextPoll = {};
        for (int i = 0; i < 3 && nextPoll == Clock::time_point{}; ++i) tick();
        if (nextPoll == Clock::time_point{}) return -1;
        return publishedFrame().at("factions").size() == 2 ? counted - before : -1;
    };
    if (rowsRead(230) != 2) return 46;
    sectors = 7;
    if (rowsRead(230) != 0 || publishedFrame()["factions"][0]["sectors"] != 5) return 91;
    if (rowsRead(231) != 2 || publishedFrame()["factions"][0]["sectors"] != 7 || rowsRead(233) != 0) return 92;
    // The clock can jump to the loaded game's time before it stops.
    if (rowsRead(900) != 0 || rowsRead(900) != 0 || rowsRead(902) != 2 || rowsRead(904) != 0) return 48;
    emit("control|sol_macro|clear|split|argon|Zyarth Patriarchy|Sol|Argon Federation");
    if (rowsRead(906) != 2 || rowsRead(908) != 0) return 47;
    // Forced refresh while paused, followed by a transfer mid-batch.
    if (rowsRead(908) != 0) return 84;
    emit("control|sol_macro|clear|argon|split|Argon Federation|Zyarth Patriarchy|Sol");
    sectors = 5;
    if (rowsRead(908) != 2 || publishedFrame()["factions"][0]["sectors"] != 5 || rowsRead(908) != 0) return 85;
    emit("control|sol_macro|clear|split|argon|Zyarth Patriarchy|Argon Federation|Sol");
    nextPoll = {};
    tick();
    if (rows.size() != 1) return 86;
    emit("control|sol_macro|clear|argon|split|Argon Federation|Zyarth Patriarchy|Sol");
    if (!rows.empty()) return 87;
    tick();
    if (rows.size() != 1 || rowsRead(909) != 2 || rowsRead(910) != 0) return 88;
    if (rowsRead(100) != 2 || rowsRead(100) != 0 || rowsRead(101) != 2) return 89;
    gameTime = 230;
    tick();
    start();
    if (collection.sequence) return 25;
    if (timings.report(Clock::now())["session"]["count"] != 0) return 21;
    if (!sectorOwners.empty() || !nextSector.empty()) return 13;
    for (size_t i = 0; i < 151; ++i)
        emit(("owner|boron|Quiet sector " + std::to_string(i)).c_str());
    emit("owner|player|Player's Landing");
    emit("owner|ownerless|Unclaimed");
    emit("owner|split|Eleventh Hour");
    emit("owner|argon|Sector|With bar");
    emit("owner|unknown|Quiet sector 0");
    emit("owner||Bad");
    emit("owner|split");
    emit("owner|argon|");
    if (sectorOwners.size() != 155 || sequence || !recent.empty()) return 14;
    emit("asset|9|9|Before the first complete sweep");
    emit("sweep");
    if (assetsReady || !sweptAssets.empty()) return 15;
    emit("asset|3|1|Heretic's End");
    emit("asset|2.0|0|Player's Landing");
    emit("asset|x|0|Sol");
    emit("sweep");
    if (!assetsReady || assets.size() != 2) return 16;
    factions = {"argon", "xenon"};
    emit("plans|xenon|beachhead,0,ready,Heretic's End|prepare_for_invasion,1,,Player's Landing");
    emit("plans|argon|broken");
    emit("plans|argon");
    emit("scores|argon|xenon,-30|scaleplate,-12");
    emit("scores|xenon|argon,-31");
    if (outlookReady || plans.size() != 2 || plans["xenon"].size() != 2 || scores.size() != 1) return 17;
    emit("defences|argon|fleet,xenon,4,,Heretic's End|fleet,xenon,3.0,,Heretic's End|station,xenon+split,0,DEF-001,Heretic's End");
    emit("defences|xenon|fleet,argon,x,,Sol");
    emit("defences|split|station,xenon,0,,Sol");
    if (defences.size() != 1 || defences["argon"].size() != 2 || defences["argon"][0]["ships"] != 7) return 18;
    emit("outlook");
    factions.clear();
    emit("broken");
    emit("detail|ARG-001|fight|84|0|0||Home Fleet | Alpha");
    emit("hit|ARG-001|ship_l,ownerless|argon|xenon|6.500000e+06|Heretic's End|Behemoth");
    emit("loss|ARG-001|ship_l,ownerless|argon|xenon|0|Heretic's End|Behemoth|Alpha");
    for (const char* bad : {"100,1,209", "100,1,-3,209", "100,1,2,209x", "100,,2,209",
                            "100,1,2,3,4", "100,1,2,nan", "1e40,1,2,3", "100,0.5,2,3"})
        emit(("shortage|BAD-001|station|argon|hullparts|" + std::string(bad) + "|Sol|Hull Parts").c_str());
    // Net gaps of 7,000 and 3,000 units. A separate station has a surplus on order.
    emit("shortage|SHP-222|station,argon,active|argon|hullparts|10000,2000,1000,209|Tharka's Cascade XV|Hull Parts|ARG Depot|West");
    emit("shortage|SHP-223|station,argon,active|argon|hullparts|5000,2000,0,2.09000e+02|Tharka's Cascade XV|Hull Parts|ARG Depot|West");
    emit("shortage|SHP-224|station,argon,clear|argon|hullparts|1000,100,1200,209|Tharka's Cascade XVII|Hull Parts|Other station");
    emit("shortage|BAD-002|station,argon,test|argon|hullparts|100,10,1,209|Sol|Hull Parts|Trading Station");
    emit("shortage|BAD-003|station,argon,active|argon|hullparts|100,10,1,209|Sol|Hull Parts");
    emit("loss|BAD-004|ship_fake,split|argon|xenon|900000|Sol|Fake");
    emit("control|cluster_417_sector001_macro|clear|split|argon|Zyarth Patriarchy|Eleventh Hour|Argon Federation");
    emit("capture|XEN-900|ship_xl,argon|argon|xenon|50000000|Sol|XEN K");
    emit("built|ARG-901|ship_xl,argon|argon|argon|90000000|Sol|ARG Raptor");
    emit("census|2");
    emit("sector|sol_macro|2|Sol");
    emit("fleet|argon|s|fight|12");
    emit("fleet|teladi|m|trade|5");
    emit("priority|reef_macro|1|Reef");
    emit("fleet|xenon|l|fight|4");
    emit("sector|quiet_macro|0|Quiet");
    emit("forces|begin");
    emit("attack|xenon|beachhead|7|96.5|85|135|75|Heretic's End");
    emit("defend|argon|xenon|7|65|85|Heretic's End");
    emit("forces|end");
    emit("launch|ARG-902|argon|teladi|s|250000|ship_arg_s_macro|Sol");
    if (collection.sequence != 12 || recent.size() != 8) return 26;
    emit("sale|scavenger|argon|4200|300|energycells");
    // This operator has no faction enumeration or discovered map entry.
    // Test the entire path from MD messages to the companion's shared ring.
    emit("factory|begin");
    emit("rates|begin");
    emit("rates|site|0x51310|TST-001|paranid");
    emit("factory|TST-001|paranid|refinedmetals|full|2|");
    emit("factory|end");
    emit("rates|end|1");
    emit("rates|begin");
    if (sequence != 8 || !watching) return 10;
    nextPoll = Clock::now();
    tick();
    if (rows.size() != 1) return 2;
    tick();
    if (rows.size() != 2) return 3;
    tick();
    if (!active || !rows.empty()) return 4;
    const auto first = publishedFrame().at("performance");
    if (first["count"] != 2 || first["stages"]["snapshot"]["count"] != 0 ||
        first["stages"]["survey"]["count"] < 151 || first["stages"]["outlook"]["count"] == 0) return 22;
    if (const int failed = testMap()) return failed;
    galnet::map::session = session;
    // Publication cost can only be measured after the snapshot has been sent.
    nextPoll = Clock::now() + 2s;
    tick();
    nextPoll = Clock::now();
    tick();
    tick();
    tick();
    if (galnet::map::dirty) return 38;
    // The bridge's own figures include the map's share. One feed must survive the loss of the other.
    if (publishedFrame().at("performance")["stages"]["map"]["count"] < 4000) return 39;
    galnet::map::nextBeat = {};
    active = false;
    tick();
    active = true;
    if (galnet::map::nextBeat == Clock::time_point{}) return 40;
    std::cout << "published" << std::endl;
    std::cin.get();
    x4native_shutdown();
    return active || view || mapping || collection.memory || collection.handle || galnet::map::active || galnet::map::view ||
           galnet::map::mapping ? 5 : 0;
}
