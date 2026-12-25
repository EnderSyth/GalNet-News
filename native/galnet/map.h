#pragma once

// The map feed of the GalNet bridge, on a channel of its own. The mission script md/galnet_map.xml decides
// what is shared and sends it as text. This file only collects complete sections and copies them to shared
// memory. bridge.cpp calls start, observe, tick and close.
//
// Layout of the mapping, little-endian:
//   0 revision (u32, odd while writing)   4 payload length (u32)   8 publication time (u64, Unix ms)
//   16 game time (f64)                    24 session (40 bytes)    64 payload (UTF-8)
// The payload holds each section as "#name|game time completed|truncated" followed by its rows.
namespace galnet::map {
namespace {
using Clock = std::chrono::steady_clock;
using namespace std::chrono_literals;
constexpr size_t capacity = 1 << 20, header = 64;
// Five full sections still fit, so a crowded galaxy cannot overflow the mapping.
constexpr size_t sectionLimit = 200 * 1024;
#ifdef GALNET_TEST
constexpr auto mappingName = L"Local\\X4Mods.GalNet.Map.test";
#else
constexpr auto mappingName = L"Local\\X4Mods.GalNet.Map.v1";
#endif
constexpr auto eventName = "galnet.map";

struct Section {
    std::string_view name;
    std::string ready, pending;
    double completed = -1;  // Negative until the first complete section.
    bool open = false, cut = false, pendingCut = false;
    double started = 0, duration = 0;
    size_t pendingRows = 0, rows = 0, maxBatch = 0;
};
std::array<Section, 5> sections{{{"player"}, {"own"}, {"contacts"}, {"stations"}, {"space"}}};

HANDLE mapping = nullptr;
char* view = nullptr;
bool active = false, dirty = false;
Clock::time_point nextPublish, nextBeat;
std::string session;
uint64_t loadedAt = 0;
Performance timings;
Clock::time_point previousFrame;
bool receivedBatch = false;
struct Intervals {
    uint64_t frames = 0, over33ms = 0;
    double maxMs = 0;
    void add(double ms) {
        ++frames;
        if (ms > 33.33) ++over33ms;
        maxMs = std::max(maxMs, ms);
    }
    nlohmann::json report() const {
        return {{"frames", frames}, {"over33ms", over33ms}, {"maxMs", maxMs}};
    }
};
Intervals withBatch, withoutBatch, contactFrames;
bool contactQuery = false;

// Optional query experiment. Lua delivery can lag a simulation tick. Keep the
// previous, coincident and following UI intervals, not a fictitious query timer.
struct Trial {
    int candidates = 0;
    double before = 0, during = 0, after = 0;
};
struct Comparison {
    std::array<Trial, 30> trials{};
    size_t count = 0;
    std::string_view name;
};
std::array<Comparison, 3> queries;
Trial *pending = nullptr, *finishing = nullptr;
double lastGap = 0;

uint64_t wallTime() {
    return std::chrono::duration_cast<std::chrono::milliseconds>(
        std::chrono::system_clock::now().time_since_epoch()).count();
}

void receive(std::string_view message) {
    const auto first = message.find('|');
    if (first == std::string_view::npos) return;
    const auto second = message.find('|', first + 1);
    if (second == std::string_view::npos) return;
    const auto name = message.substr(0, first), flags = message.substr(first + 1, second - first - 1);
    const auto rows = message.substr(second + 1);
    if (name == "probe") {
        if (!debug) return;
        for (auto& q : queries) {
            if (q.name != flags || q.count == q.trials.size() || pending || finishing) continue;
            int candidates = 0;
            if (std::from_chars(rows.data(), rows.data() + rows.size(), candidates).ec != std::errc{}) return;
            pending = &q.trials[q.count];
            pending->candidates = candidates;
            pending->before = lastGap;
        }
        return;
    }
    const auto section = std::find_if(sections.begin(), sections.end(), [&](const Section& s) { return s.name == name; });
    if (section == sections.end()) return;
    if (flags.find('b') != std::string_view::npos) {
        if (name == "contacts") contactQuery = true;
        section->started = x4n::game()->GetCurrentGameTime();
        section->pendingRows = 0;
        section->pending.clear();
        section->pendingCut = false;
        section->open = true;
    }
    // A load can resume in the middle of a survey. Wait for the next one to start.
    if (!section->open) return;
    const size_t count = std::count(rows.begin(), rows.end(), '\n') + (!rows.empty() && rows.back() != '\n');
    section->maxBatch = std::max(section->maxBatch, count);
    if (section->pending.size() + rows.size() < sectionLimit) {
        section->pendingRows += count;
        section->pending.append(rows);
        if (!rows.empty() && rows.back() != '\n') section->pending.push_back('\n');
    } else {
        section->pendingCut = true;
    }
    if (flags.find('e') != std::string_view::npos) {
        std::swap(section->ready, section->pending);
        section->cut = section->pendingCut;
        section->completed = x4n::game()->GetCurrentGameTime();
        section->duration = section->completed - section->started;
        section->rows = section->pendingRows;
        section->open = false;
        dirty = true;
    }
}

void observe(const char* message) {
    if (!active || !message) return;
    if (!debug) return receive(message);
    const auto start = Clock::now();
    receive(message);
    timings.observe(Performance::Survey, Clock::now() - start);
    receivedBatch = true;
}

void close() {
    if (view) UnmapViewOfFile(view);
    if (mapping) CloseHandle(mapping);
    view = nullptr;
    mapping = nullptr;
    active = false;
}

// The page needs the length of each survey to judge its age. The timings are for debugging.
nlohmann::json report() {
    auto report = nlohmann::json::object();
    if (debug) {
        // Reuse GalNet's frame accounting. The gap between UI ticks is not MD execution time.
        report = timings.report(Clock::now());
        report["withBatch"] = withBatch.report();
        report["withoutBatch"] = withoutBatch.report();
        report["contactFrames"] = contactFrames.report();
        for (const auto& q : queries) {
            for (size_t i = 0; i < q.count; ++i) {
                const auto& t = q.trials[i];
                report["queries"][std::string(q.name)].push_back({
                    t.candidates, t.before, t.during, t.after});
            }
        }
    }
    for (const auto& s : sections) {
        report["sections"][std::string(s.name)] = {
            {"rows", s.rows}, {"seconds", s.duration}, {"maxBatch", s.maxBatch}};
    }
    return report;
}

// Single writer. The reader accepts a copy only if the revision stayed unchanged and even.
void publish(bool payload) {
    std::string metrics;
    if (payload) metrics = "#metrics|" + std::to_string(loadedAt) + "|0\n" + report().dump() + "\n";
    auto* revision = reinterpret_cast<volatile LONG*>(view);
    InterlockedIncrement(revision);
    if (payload) {
        size_t length = 0;
        const auto put = [&](std::string_view text) {
            std::memcpy(view + header + length, text.data(), text.size());
            length += text.size();
        };
        // Reserve a KiB for section headers, regardless of the size of the stats object.
        if (metrics.size() < capacity - header - sections.size() * sectionLimit - 1024) put(metrics);
        for (const auto& s : sections) {
            if (s.completed < 0) continue;
            put("#" + std::string(s.name) + "|" + std::to_string(s.completed) + "|" + (s.cut ? "1" : "0") + "\n");
            put(s.ready);
        }
        const auto size = static_cast<uint32_t>(length);
        std::memcpy(view + 4, &size, 4);
    }
    const uint64_t published = wallTime();
    const double time = x4n::game()->GetCurrentGameTime();
    std::memcpy(view + 8, &published, 8);
    std::memcpy(view + 16, &time, 8);
    std::memset(view + 24, 0, 40);
    std::memcpy(view + 24, session.data(), std::min<size_t>(session.size(), 40));
    InterlockedIncrement(revision);
}

void resetTimings() {
    timings = {};
    previousFrame = {};
    receivedBatch = false;
    withBatch = withoutBatch = contactFrames = {};
    contactQuery = false;
    queries = {};
    queries[0].name = "control";
    queries[1].name = "visible";
    queries[2].name = "bulk";
    pending = finishing = nullptr;
    lastGap = 0;
    // A paused game sends no new sections. Drop the old timing block on the next tick.
    if (active && !debug) {
        dirty = true;
        nextPublish = {};
    }
}

void start(const std::string& id) {
    close();
    session = id;
    loadedAt = wallTime();
    resetTimings();
    for (auto& s : sections) s = Section{s.name};
    mapping = CreateFileMappingW(INVALID_HANDLE_VALUE, nullptr, PAGE_READWRITE, 0, capacity, mappingName);
    if (mapping) view = static_cast<char*>(MapViewOfFile(mapping, FILE_MAP_WRITE, 0, 0, capacity));
    if (!view) {
        close();
        x4n::log::error("Cannot open the local GalNet map channel");
        return;
    }
    dirty = true;
    nextPublish = nextBeat = {};
    active = true;
}

// Coalesce completed sections. A heartbeat updates only the header, even when paused.
// Returns whether the sections went along.
bool send(Clock::time_point now) {
    const bool payload = dirty && now >= nextPublish;
    if (!payload && now < nextBeat) return false;
    publish(payload);
    if (payload) {
        dirty = false;
        nextPublish = now + 1s;
    }
    nextBeat = now + 250ms;
    return payload;
}

void tick() {
    if (!active) return;
    const auto now = Clock::now();
    if (!debug) {
        send(now);
        return;
    }
    const bool firstFrame = previousFrame == Clock::time_point{};
    if (!firstFrame) {
        lastGap = std::chrono::duration<double, std::milli>(now - previousFrame).count();
        (receivedBatch ? withBatch : withoutBatch).add(lastGap);
        if (contactQuery) contactFrames.add(lastGap);
    }
    contactQuery = false;
    if (finishing) {
        finishing->after = lastGap;
        for (auto& q : queries)
            if (q.count < q.trials.size() && finishing == &q.trials[q.count]) ++q.count;
        dirty = true;
    }
    finishing = pending;
    if (finishing) finishing->during = lastGap;
    pending = nullptr;
    previousFrame = now;
    receivedBatch = false;
    const auto stage = send(now) ? Performance::Snapshot : Performance::Idle;
    const auto end = Clock::now();
    timings.finish(end, stage, end - now);
    // The first completed measurement should reach a paused map, too.
    if (firstFrame) dirty = true;
}
} // namespace
} // namespace galnet::map
