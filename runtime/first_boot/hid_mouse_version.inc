    // SDK 21.4 requests its version-one MouseState layout through CMIF 3150.
    svc.add_cmd(3150, "SetMouseLibraryVersion", [](ipc::Request& req, ipc::Response&) -> uint32_t {
        if (req.in_size < 16) return kernel::kInvalidSize;
        const auto applet_user = req.arg<uint64_t>(8);
        const auto version = req.arg<uint32_t>(0);
        if (version != 1) return kernel::kOutOfRange;
        // The existing basic MouseState ring supports this layout.
        static std::map<uint64_t, uint32_t> mouse_versions;
        std::lock_guard<std::mutex> lock(st().mu);
        mouse_versions[applet_user] = version;
        NXLOG_I("hid", "SetMouseLibraryVersion: aruid=0x%llx version=%u",
                static_cast<unsigned long long>(applet_user), version);
        return 0;
    });
