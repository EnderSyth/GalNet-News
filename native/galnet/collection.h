#pragma once

// A separate bounded replay buffer for analytics. One writer on the UI thread.
// The main snapshot announces the last completed sequence. No reader handshake.
namespace galnet {
#ifdef GALNET_TEST
constexpr auto collectionName = L"Local\\X4Mods.GalNet.Collection.test";
#else
constexpr auto collectionName = L"Local\\X4Mods.GalNet.Collection.v1";
#endif

struct Collection {
    static constexpr size_t slots = 2048, stride = 1024, header = 64;
    HANDLE handle = nullptr;
    char* memory = nullptr;
    uint64_t sequence = 0;

    void close() {
        if (memory) UnmapViewOfFile(memory);
        if (handle) CloseHandle(handle);
        *this = {};
    }

    bool open() {
        handle = CreateFileMappingW(INVALID_HANDLE_VALUE, nullptr, PAGE_READWRITE, 0,
                                    slots * stride, collectionName);
        if (handle) memory = static_cast<char*>(MapViewOfFile(handle, FILE_MAP_WRITE, 0, 0, slots * stride));
        if (!memory) close();
        return memory != nullptr;
    }

    void record(const std::string& session, double stamp, std::string_view message) {
        if (!memory) return;
        char* slot = memory + (sequence++ % slots) * stride;
        // Oversized rows are explicit gaps. Never truncate a sector or count.
        auto length = static_cast<uint32_t>(message.size() <= stride - header ? message.size() : 0);
        auto* revision = reinterpret_cast<volatile LONG*>(slot);
        // Recover even if a prior writer exited partway through this slot.
        const LONG writing = *revision | 1;
        InterlockedExchange(revision, writing);
        std::memcpy(slot + 4, &length, 4);
        std::memcpy(slot + 8, &stamp, 8);
        std::memcpy(slot + 16, &sequence, 8);
        std::memset(slot + 24, 0, 40);
        std::memcpy(slot + 24, session.data(), std::min<size_t>(session.size(), 40));
        std::memcpy(slot + header, message.data(), length);
        InterlockedIncrement(revision);
    }
};
} // namespace galnet
