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

int main() {
    if (!testTimings()) return 19;
    X4GameFunctions g{};
    g.GetNumAllFactions = [](bool) { return 3u; };
    g.GetAllFactions = [](const char** result, uint32_t, bool) {
        result[0] = "argon";
        result[1] = "xenon";
        result[2] = "player";
        return 3u;
    };
    static int counted = 0;
    g.GetNumSectorsByOwner = [](const char*) { ++counted; return 5u; };
    g.IsFactionHostileToFaction = [](const char*, const char*) { return true; };
    g.IsFactionAllyToFaction = g.IsFactionEnemyToFaction = [](const char*, const char*) { return false; };
    g.GetPlayerOccupiedShipID = g.GetPlayerObjectID = []() -> UniverseID { return 7; };
    g.GetPlayerFactionName = [](bool raw) { return raw ? "Orion Logistics" : "Pilot"; };
    g.GetContextByClass = [](UniverseID, const char*, bool) -> UniverseID { return 8; };
    g.GetComponentName = [](UniverseID id) { return id == 7 ? "Scout" : "Heretic's End"; };
    static double gameTime = 230;
    g.GetCurrentGameTime = [] { return gameTime; };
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
    // Rows read while the clock stood still are read again for each snapshot. Later sets are kept.
    recent.clear();
    const auto rowsRead = [&](double time) {
        gameTime = time;
        const int before = counted;
        nextPoll = {};
        while (nextPoll == Clock::time_point{}) tick();
        return publishedFrame().at("factions").size() == 2 ? counted - before : -1;
    };
    if (rowsRead(230) != 2 || rowsRead(230) != 2 || rowsRead(231) != 2 || rowsRead(233) != 0) return 46;
    // The clock can jump to the loaded game's time before it stops.
    if (rowsRead(900) != 0 || rowsRead(900) != 2 || rowsRead(902) != 2 || rowsRead(904) != 0) return 48;
    emit("control|sol_macro|clear|split|argon|Zyarth Patriarchy|Sol|Argon Federation");
    if (rowsRead(906) != 2 || rowsRead(908) != 0) return 47;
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
