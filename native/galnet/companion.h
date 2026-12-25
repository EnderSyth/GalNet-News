#pragma once

#include <filesystem>
#include <memory>
#pragma comment(lib, "ws2_32.lib")

// The loader uses a live copy of the DLL in the same native directory.
extern "C" IMAGE_DOS_HEADER __ImageBase;

namespace galnet::companion {
namespace fs = std::filesystem;

struct Close {
    void operator()(HANDLE h) const noexcept { CloseHandle(h); }
};
using Handle = std::unique_ptr<void, Close>;

inline unsigned port() {
    wchar_t value[6]{};
    SetLastError(ERROR_SUCCESS);
    const DWORD n = GetEnvironmentVariableW(L"GALNET_PORT", value, 6);
    if (!n) return GetLastError() == ERROR_ENVVAR_NOT_FOUND ? 8474 : 0;
    if (n >= 6) return 0;
    unsigned result = 0;
    for (DWORD i = 0; i < n; ++i) {
        if (value[i] < L'0' || value[i] > L'9') return 0;
        result = result * 10 + (value[i] - L'0');
    }
    return result <= 65535 ? result : 0;
}

// Respect an already-running standalone server, including older versions.
// A bind probe never listens or connects, and works when Windows hides other
// processes' socket tables. The companion still performs the definitive bind.
inline int checkPort(unsigned number) {
    WSADATA data{};
    if (const int error = WSAStartup(MAKEWORD(2, 2), &data)) return error;
    const SOCKET probe = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    int error = 0;
    if (probe == INVALID_SOCKET) {
        error = WSAGetLastError();
    } else {
        sockaddr_in address{};
        address.sin_family = AF_INET;
        address.sin_port = htons(static_cast<unsigned short>(number));
        address.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
        if (bind(probe, reinterpret_cast<const sockaddr*>(&address), sizeof(address)) == SOCKET_ERROR)
            error = WSAGetLastError();
        closesocket(probe);
    }
    WSACleanup();
    return error;
}

inline void launch() {
    std::wstring path(32768, L'\0');
    const DWORD length = GetModuleFileNameW(reinterpret_cast<HMODULE>(&__ImageBase), path.data(),
                                            static_cast<DWORD>(path.size()));
    if (!length || length >= path.size()) {
        x4n::log::error("GalNet could not locate the bridge DLL");
        return;
    }
    path.resize(length);
    const auto folder = fs::path(path).parent_path().parent_path() / L"companion";
    const auto exe = folder / L"GalNet.exe";
    if (GetFileAttributesW((folder / L"manual-only.txt").c_str()) != INVALID_FILE_ATTRIBUTES) {
        x4n::log::info("GalNet companion set to manual startup");
        return;
    }
    if (GetFileAttributesW(exe.c_str()) == INVALID_FILE_ATTRIBUTES) {
        x4n::log::info("No bundled GalNet.exe; standalone companion supported");
        return;
    }
    const auto number = port();
    if (!number) {
        x4n::log::error("Invalid GALNET_PORT, skipping companion launch");
        return;
    }

    // A named object is reserved atomically before CreateProcess. The child
    // keeps it alive through DLL unloads and even before Python binds its port.
    const auto name = L"Local\\X4Mods.GalNet.Companion." + std::to_wstring(number);
    SECURITY_ATTRIBUTES sa{sizeof(sa), nullptr, TRUE};
    Handle guard(CreateMutexW(&sa, FALSE, name.c_str()));
    const auto status = GetLastError();
    if (!guard) {
        x4n::log::error("GalNet instance reservation failed ({})", status);
        return;
    }
    if (status == ERROR_ALREADY_EXISTS) {
        x4n::log::info("GalNet companion already reserved on port {}", number);
        return;
    }
    if (const int error = checkPort(number)) {
        x4n::log::info("GalNet port {} in use or unavailable ({}), skipping launch", number, error);
        return;
    }

    // Pass a wait-only handle to this process. A PID can be recycled, and
    // X4N_SHUTDOWN also fires for UI reloads. Neither is a reliable exit signal.
    HANDLE parent = nullptr;
    if (!DuplicateHandle(GetCurrentProcess(), GetCurrentProcess(), GetCurrentProcess(),
                         &parent, SYNCHRONIZE, TRUE, 0)) {
        x4n::log::error("GalNet game handle failed ({})", GetLastError());
        return;
    }
    Handle game(parent);
    HANDLE handles[] = {game.get(), guard.get()};
    STARTUPINFOEXW si{};
    si.StartupInfo.cb = sizeof(si);
    SIZE_T bytes = 0;
    InitializeProcThreadAttributeList(nullptr, 1, 0, &bytes);
    std::vector<unsigned char> buffer(bytes);
    si.lpAttributeList = reinterpret_cast<LPPROC_THREAD_ATTRIBUTE_LIST>(buffer.data());
    if (!bytes || !InitializeProcThreadAttributeList(si.lpAttributeList, 1, 0, &bytes)) {
        x4n::log::error("GalNet startup attributes failed ({})", GetLastError());
        return;
    }
    std::unique_ptr<_PROC_THREAD_ATTRIBUTE_LIST, decltype(&DeleteProcThreadAttributeList)>
        attributes(si.lpAttributeList, DeleteProcThreadAttributeList);
    if (!UpdateProcThreadAttribute(si.lpAttributeList, 0, PROC_THREAD_ATTRIBUTE_HANDLE_LIST,
                                   handles, sizeof(handles), nullptr, nullptr)) {
        x4n::log::error("GalNet restricted handle list failed ({})", GetLastError());
        return;
    }
    auto command = L"\"" + exe.native() + L"\" --game-handle " + std::to_wstring(reinterpret_cast<uintptr_t>(parent))
                 + L" --instance-handle " + std::to_wstring(reinterpret_cast<uintptr_t>(guard.get()))
                 + (debug ? L" --debug" : L"") + (x4n::settings::get_bool("lan") ? L" --lan" : L"");
    PROCESS_INFORMATION process{};
    if (!CreateProcessW(exe.c_str(), command.data(), nullptr, nullptr, TRUE,
                        // The game comes first when both want the same core.
                        CREATE_NO_WINDOW | EXTENDED_STARTUPINFO_PRESENT | BELOW_NORMAL_PRIORITY_CLASS,
                        nullptr, folder.c_str(),
                        &si.StartupInfo, &process)) {
        x4n::log::error("GalNet.exe launch failed ({})", GetLastError());
        return;
    }
    CloseHandle(process.hThread);
    CloseHandle(process.hProcess);
    x4n::log::info("Started GalNet.exe pid {} on port {}", process.dwProcessId, number);
}
} // namespace galnet::companion
