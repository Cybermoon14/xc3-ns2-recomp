# Steam integration validation

Windows registry entries select a verified Steam root with steam.exe and a local userdata structure. The integration enumerates numeric account folders, uses masked suffixes in selection, and never reads Steam login or authentication records.

Binary KeyValues parsing recognizes the standard nested object, string, integer and other supported wire values. It retains case, order and opaque payload bytes where no owned field changes. Unexpected wire types and malformed files block writes. The owned shortcut is identified by the Ouroboros title and its dedicated launch option. Existing app ID and unrelated metadata survive updates. New entries use the standard non-Steam shortcut ID convention and carry the existing Ouroboros icon.

The read-only host format audit observed a 1,962-byte database with four entries. It parsed and serialized byte-for-byte in memory. Development writes used separate synthetic profiles. Tests cover ordinary and nonstandard roots, multiple accounts, no Steam, missing and empty shortcuts files, add/update/deduplication/removal, spaces and Unicode, unknown fields, unrelated shortcuts, damaged data and Steam running. The code rechecks Steam state and original bytes immediately before atomic replacement and keeps a bounded local backup for an existing file.

Real Steam Input, the desktop overlay and Big Picture need an interactive test. Library artwork beyond the authorized launcher icon remains unevaluated.

[Binary Steam shortcut structure](https://reverseengineering.wiki/index.php/Format%3ASteam_client_data_files)
