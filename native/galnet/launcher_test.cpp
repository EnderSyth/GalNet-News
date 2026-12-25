// Exercise the real staged DLL like X4Native's copy-on-load loader. Only
// registration is simulated. Never invoke a publisher or touch the game.
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <x4n_core.h>
#include <iostream>
#include <string>

int wmain(int argc, wchar_t** argv) {
    if (argc != 2) return 1;
    X4GameFunctions g{};
    g.GetNumAllFactions = [](bool) { return 0u; };
    g.GetAllFactions = [](const char**, uint32_t, bool) { return 0u; };
    g.GetNumSectorsByOwner = [](const char*) { return 0u; };
    g.IsFactionHostileToFaction = g.IsFactionAllyToFaction = g.IsFactionEnemyToFaction =
        [](const char*, const char*) { return false; };
    g.GetPlayerOccupiedShipID = g.GetPlayerObjectID = []() -> UniverseID { return 0; };
    g.GetContextByClass = [](UniverseID, const char*, bool) -> UniverseID { return 0; };
    g.GetComponentName = [](UniverseID) { return ""; };
    g.GetCurrentGameTime = [] { return 0.0; };
    g.GetNumCurrentMissionOffers = [](bool) { return 0u; };
    g.GetActiveMissionID = []() -> uint64_t { return 0; };
    g.GetMissionIDDetails2 = [](uint64_t) { return MissionDetails2{}; };
    X4NativeAPI api{};
    api.game = &g;
    api.get_x4native_version = [] { return X4_GAME_VERSION_LABEL; };
    api.log = [](int, const char* line) { std::cout << line << '\n'; };
    api.register_lua_bridge = [](const char*, const char*) { return 0; };
    api.subscribe = [](const char*, X4NativeEventCallback, void*, void*) { return 1; };
    api.unsubscribe = [](int) {};
    static bool debug = false;
    // Never turn on network access here: Windows would ask the user to open its firewall for a test build.
    api.get_setting_bool = [](const char* key, int, void*) { return static_cast<int>(debug && std::string(key) == "debug"); };

    HMODULE module = nullptr;
    auto unload = [&] {
        if (!module) return;
        auto shutdown = reinterpret_cast<void(*)()>(GetProcAddress(module, "x4native_shutdown"));
        if (shutdown) shutdown();
        FreeLibrary(module);
        module = nullptr;
    };
    for (std::string command; std::getline(std::cin, command); ) {
        unload();
        if (command == "exit") break;
        debug = command == "load debug";
        if (command.starts_with("load")) {
            module = LoadLibraryW(argv[1]);
            if (!module) return 2;
            auto init = reinterpret_cast<int(*)(X4NativeAPI*)>(GetProcAddress(module, "x4native_init"));
            if (!init || init(&api) != X4NATIVE_OK) return 3;
        }
        std::cout << "ready" << std::endl;
    }
    unload();
}
