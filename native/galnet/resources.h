#pragma once

#include <array>
#include <charconv>
#include <chrono>
#include <cmath>
#include <deque>
#include <map>
#include <string>
#include <string_view>
#include <unordered_set>
#include <x4n_ware.h>

namespace galnet {

// The Mission Director already walks every sector for the factory survey.
// Consume that same bounded list, including stations outside the player's map.
// IDs are valid only in this load and never leave the game process.
struct ResourceSurvey {
    using Clock = std::chrono::steady_clock;
    static constexpr const char* wares[] = {
        "energycells", "ore", "silicon", "ice", "hydrogen", "helium", "methane", "scrapmetal"};
    // Input consumption in the order above, then Energy Cell production.
    using Rates = std::array<double, std::size(wares) + 1>;
    static constexpr double cadence = 240;  // minimum game seconds between starts
    static constexpr double idleLimit = 300;  // game seconds without any progress
    static constexpr size_t maxSites = 65536, maxOwners = 512;
    struct Site {
        UniverseID id;
        std::string code, owner;
    };
    struct Totals {
        Rates rates{};
        uint32_t count = 0, skipped = 0;
    };
    bool enabled = true, available = false, closed = false, announced = false;
    Clock::time_point due{};
    double started = -1, next = 0, previous = -1, progress = -1;
    std::deque<Site> pending;
    std::unordered_set<UniverseID> seen;
    std::map<std::string, Totals> owners;
    uint32_t received = 0, counted = 0, skipped = 0, invalid = 0, changed = 0, transfers = 0, badRates = 0;
    uint64_t completed = 0, aborted = 0, sampled = 0;
    const char* lastFailure = "";
    uint32_t lastSites = 0;
    double lastDuration = 0;

    const char* state() const {
        return !enabled ? "off" : available ? "on" : "unsupported";
    }

    void reset(bool collect, X4GameFunctions* g) {
        *this = {};
        enabled = collect;
        available = g && g->GetCurrentGameTime && g->GetPlayerObjectID &&
            g->GetContainerWareConsumption && g->GetContainerWareProduction &&
            g->IsValidComponent && g->IsComponentClass && g->IsComponentOperational && g->GetObjectIDCode;
    }

    void cancel() {
        started = previous = progress = -1;
        next = 0;
        due = {};
        closed = announced = false;
        pending.clear();
        seen.clear();
        owners.clear();
    }

    void abort(const char* why, double now, Collection& channel, const std::string& session) {
        channel.record(session, now, "resource|gap");
        ++aborted;
        lastFailure = why;
        cancel();
    }

    static bool number(std::string_view value, uint64_t& result, int base) {
        if (value.empty()) return false;
        const auto end = value.data() + value.size();
        const auto parsed = std::from_chars(value.data(), end, result, base);
        return parsed.ec == std::errc{} && parsed.ptr == end;
    }

    // Receive only IDs and ownership in the MD callback. Never run rate queries
    // in a burst here. A new sweep cannot displace a sealed one still draining.
    void receive(std::string_view msg, double now, Collection& channel, const std::string& session) {
        if (!enabled || !available || !channel.memory || closed || !std::isfinite(now) || now < 0) return;
        if (msg == "begin") {
            if (started >= 0) abort("missing end", now, channel, session);
            if (now < next) return;
            started = progress = now;
            received = counted = skipped = invalid = changed = transfers = badRates = 0;
            return;
        }
        if (started < 0) return;  // Joined mid-sweep, disabled or between samples.
        if (msg.starts_with("end|")) {
            uint64_t expected = 0;
            if (!number(msg.substr(4), expected, 10) || !expected || expected != received)
                return abort("site count", now, channel, session);
            closed = true;
            progress = now;
            return;
        }
        if (!msg.starts_with("site|") || received >= maxSites)
            return abort("site format or limit", now, channel, session);
        msg.remove_prefix(5);
        const auto a = msg.find('|');
        const auto b = a == msg.npos ? msg.npos : msg.find('|', a + 1);
        if (b == msg.npos || b <= a+1 || b-a > 33 || b+1 >= msg.size() || msg.size()-b-1 > 80)
            return abort("site fields", now, channel, session);
        auto id = msg.substr(0,a);
        if (id.starts_with('[') && id.ends_with(']')) id = id.substr(1,id.size()-2);
        const bool hex = id.starts_with("0x") || id.starts_with("0X");
        uint64_t value = 0;
        if (!number(id.substr(hex ? 2 : 0), value, hex ? 16 : 10) || !value)
            return abort("station ID", now, channel, session);
        const auto owner = msg.substr(b+1);
        if (owner.find_first_not_of("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-") != msg.npos)
            return abort("operator", now, channel, session);
        ++received;
        progress = now;
        if (!seen.insert(value).second) return; // A station may be visited twice.
        pending.push_back({value, std::string(msg.substr(a+1,b-a-1)), std::string(owner)});
    }

    void sample(X4GameFunctions* g, const Site& site, Totals& totals) {
        const auto station = site.id;
        // A station may disappear while queued. Confirm its identity before
        // making the rate queries. Ownership is taken at the MD visit.
        // IsStation also checks discovery. Only the component class matters
        // here, since the station came from the galaxy-wide MD survey.
        if (!g->IsValidComponent(station) || !g->IsComponentClass(station, "station") ||
            !g->IsComponentOperational(station)) {
            ++invalid;
            return;
        }
        const char* code = g->GetObjectIDCode(station);
        if (!code || site.code != code) {
            ++changed;
            return;
        }
        if (g->GetOwnerDetails) {
            const char* current = g->GetOwnerDetails(station).factionID;
            if (current && *current && std::string_view(current) != "unknown" && site.owner != current) {
                ++transfers;
                return;
            }
        }
        Rates rates{};
        for (size_t i = 0; i < rates.size(); ++i) {
            const auto value = i == std::size(wares) ? g->GetContainerWareProduction(station, wares[0], false)
                                                    : g->GetContainerWareConsumption(station, wares[i], false);
            if (!std::isfinite(value) || value < 0 || value > 1e11) {
                ++badRates;
                return;
            }
            rates[i] = value;
        }
        for (size_t i = 0; i < rates.size(); ++i) totals.rates[i] += rates[i];
        ++totals.count;
        ++counted;
        ++sampled;
    }

    void finish(double now, Collection& channel, const std::string& session) {
        if (!counted || skipped > std::max(2u, counted / 100))
            return abort("incomplete coverage", now, channel, session);
        uint32_t rows = 0;
        for (const auto& [id, totals] : owners) {
            if (!totals.count) continue;
            std::string text = "resource|row|" + id + "|" + std::to_string(totals.count);
            for (auto rate : totals.rates) text += "|" + std::to_string(rate);
            text += "|" + std::to_string(totals.skipped);
            channel.record(session, now, text);
            ++rows;
        }
        channel.record(session, now, "resource|end|" + std::to_string(rows) + "|" +
                       std::to_string(counted) + "|" + std::to_string(skipped));
        ++completed;
        lastSites = counted;
        lastDuration = now - started;
        const double again = started + cadence;
        cancel();
        next = again;
    }

    void tick(Clock::time_point wall, X4GameFunctions* g, Collection& channel, const std::string& session) {
        if (!enabled || !available || started < 0 || !channel.memory || wall < due) return;
        const double now = g->GetCurrentGameTime();
        due = wall + std::chrono::milliseconds(100);
        if (!std::isfinite(now) || now == previous || !g->GetPlayerObjectID()) return;
        if (now < started || now < previous) return abort("clock reset", now, channel, session);
        previous = now;
        if (!announced) {
            std::string text = "resource|begin|3";
            for (auto ware : wares)
                text += "|" + std::to_string(x4n::ware::get_field_int(ware, "volume").value_or(0));
            channel.record(session, started, text);
            announced = true;
        }
        if (!pending.empty()) {
            const auto& site = pending.front();
            auto& totals = owners[site.owner];
            if (owners.size() > maxOwners || totals.count >= 8192)
                return abort("operator limit", now, channel, session);
            const auto before = counted;
            sample(g, site, totals);
            if (counted == before) {
                ++skipped;
                ++totals.skipped;
            }
            pending.pop_front();
            progress = now;
            due = wall + std::chrono::milliseconds(20);
        }
        if (closed && pending.empty()) finish(now, channel, session);
        else if (now - progress > idleLimit) abort("no progress", now, channel, session);
    }
};
} // namespace galnet
