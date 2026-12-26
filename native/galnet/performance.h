#pragma once

#include <algorithm>
#include <array>
#include <chrono>
#include <cstdint>
#include <nlohmann/json.hpp>

namespace galnet {

// The "debug" setting in x4native.json, off by default. All measuring below depends on it.
inline bool debug = false;

// X4Native dispatches observations and frame callbacks on the same UI thread.
// Charge each batch of events to the tick that closes it. No sample lists,
// locks, allocation or logging on the per-event measurement path.
class Performance {
public:
    using Clock = std::chrono::steady_clock;
    using Duration = std::chrono::nanoseconds;
    enum Stage : size_t { Idle, Diplomacy, Snapshot, Incidents, Survey, Outlook, Census, Launch, Map, Resources, Factory, Sales, StageCount };

private:
    static constexpr std::array<const char*, StageCount> names{
        "idle", "diplomacy", "snapshot", "incidents", "survey", "outlook", "census", "launch", "map", "resources", "factory", "sales"};
    static constexpr std::array<int64_t, 22> boundsUs{
        1, 2, 5, 10, 20, 50, 100, 200, 300, 400, 500, 600, 700, 800, 900,
        1000, 1250, 1500, 2000, 3000, 5000, 10000};

    struct Stats {
        uint64_t count = 0;
        Duration total{}, peak{};

        void add(Duration cost) {
            ++count;
            total += cost;
            peak = std::max(peak, cost);
        }
        void merge(const Stats& other) {
            count += other.count;
            total += other.total;
            peak = std::max(peak, other.peak);
        }
        nlohmann::json report() const {
            // Round to the nearest tenth of a microsecond for transport.
            const auto ms = [](Duration d) { return ((d.count() + 50) / 100) / 10000.0; };
            return {{"count", count}, {"meanMs", ms(count ? total / static_cast<int64_t>(count) : Duration{})},
                    {"maxMs", ms(peak)}};
        }
    };
    struct Bucket {
        int64_t second = -1;
        Stats frames;
        std::array<Stats, StageCount> stages{};
        std::array<uint32_t, boundsUs.size()> bins{};
        uint32_t overHalf = 0, overOne = 0;
    };

    std::array<Bucket, 60> history{};
    std::array<Stats, StageCount> pending{};
    Stats session;
    uint64_t sessionHalf = 0, sessionOne = 0;

    static int64_t second(Clock::time_point now) {
        return std::chrono::duration_cast<std::chrono::seconds>(now.time_since_epoch()).count();
    }

public:
    void observe(Stage stage, Duration elapsed) { pending[stage].add(elapsed); }

    void finish(Clock::time_point now, Stage stage, Duration elapsed) {
        const auto stamp = second(now);
        auto& b = history[static_cast<size_t>(stamp) % history.size()];
        if (b.second != stamp) {
            b = {};
            b.second = stamp;
        }
        b.stages[stage].add(elapsed);
        auto cost = elapsed;
        for (size_t i = Incidents; i < StageCount; ++i) {
            if (!pending[i].count) continue;
            b.stages[i].merge(pending[i]);
            cost += pending[i].total;
            pending[i] = {};
        }
        b.frames.add(cost);
        session.add(cost);
        if (cost > std::chrono::microseconds(500)) { ++b.overHalf; ++sessionHalf; }
        if (cost > std::chrono::milliseconds(1)) { ++b.overOne; ++sessionOne; }
        const auto us = std::chrono::ceil<std::chrono::microseconds>(cost).count();
        const auto bin = std::lower_bound(boundsUs.begin(), boundsUs.end(), us);
        if (bin != boundsUs.end()) ++b.bins[bin - boundsUs.begin()];
    }

    // Only on publication. The in-flight tick (including this work) is
    // accounted for by finish() and is visible on the next publication.
    nlohmann::json report(Clock::time_point now) const {
        Bucket sum;
        const auto stamp = second(now);
        for (const auto& b : history) {
            if (b.second < 0 || stamp - b.second >= 60 || b.second > stamp) continue;
            sum.frames.merge(b.frames);
            sum.overHalf += b.overHalf;
            sum.overOne += b.overOne;
            for (size_t i = 0; i < StageCount; ++i) sum.stages[i].merge(b.stages[i]);
            for (size_t i = 0; i < sum.bins.size(); ++i) sum.bins[i] += b.bins[i];
        }
        auto result = sum.frames.report();
        auto upper = sum.frames.peak;
        uint64_t cumulative = 0;
        for (size_t i = 0; i < sum.bins.size(); ++i) {
            cumulative += sum.bins[i];
            if (cumulative * 100 >= sum.frames.count * 99) {
                upper = std::min(upper, Duration(std::chrono::microseconds(boundsUs[i])));
                break;
            }
        }
        result["p99UpperMs"] = std::chrono::ceil<std::chrono::microseconds>(upper).count() / 1000.0;
        result["overHalfMs"] = sum.overHalf;
        result["overOneMs"] = sum.overOne;
        result["windowSeconds"] = history.size();
        for (size_t i = 0; i < StageCount; ++i) result["stages"][names[i]] = sum.stages[i].report();
        result["session"] = session.report();
        result["session"]["overHalfMs"] = sessionHalf;
        result["session"]["overOneMs"] = sessionOne;
        return result;
    }
};
} // namespace galnet
