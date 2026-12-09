# Steam release checklist

Perform this checklist in a separate test account or after approving an actual shortcut change. Only launch the game after the project owner explicitly authorizes it.

1. Close Steam normally. In the launcher select a verified game installation, open Home and choose Add to Steam. Select the intended account and confirm.
2. Reopen Steam. Look under Non-Steam Games for **Xenoblade Chronicles 3 — Project Ouroboros** and check the existing Ouroboros icon. The target should be the selected install of xc3-launcher.exe with --steam-play. The working directory should be that launcher folder.
3. With game testing authorized, launch the entry from Steam. Confirm it starts the game directly, with the previously selected installation, settings and controls. Check the native log if it exits early.
4. Close the game and Steam. In the launcher choose Add or update again. Reopen Steam and verify the same entry and properties appear once.
5. Check controller detection and Steam Input for the shortcut. Start through Big Picture and confirm the same launch and controller behavior.
6. Apply a verified in-place launcher update to the selected launcher. Reopen Steam and confirm the shortcut still targets the same executable path, retains its existing Steam identity and launches correctly.
7. Test removal only after choosing Remove shortcut and confirming. Verify the other account's and game's shortcuts remain unchanged. The account has a shortcuts.ouroboros-backup.vdf copy after modifying an existing database.

Synthetic tests cover configured accounts, duplicate handling, update, removal, running Steam, preserved unknown fields and a stable shortcut target across launcher replacement. A real client, Steam Input and Big Picture still require the manual checks above.
