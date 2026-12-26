# Oracle

**Oracle for Windows is the web app** (`oracle/web`), served by Oracle itself (`oracle/`) and opened in its own
window. The owner decided this on 2026-12-25: rewriting it as a native Windows app was a mistake, and the
classic look is what they want. New features for Windows go here. Keep the look (`docs/dev/WEB_UI.md`): add to
the menus, dialogs and rows that exist before adding anything new to the screen.

**The native Windows app is kept as a way back** (`desktop/`, C# and WPF, last version 4.7.1). Its source, its
releases (`oracle-windows-v...`) and installed copies stay. Don't delete them, don't add features to it, and
keep the service able to serve it. Its own rules are in `desktop/Oracle-v4.7.1/AGENTS.md`.

Preserve prior histories in place and protect unsent drafts. Keep versioned release backups compressed and
separate from source.

Read `docs/dev/CORE_FEATURES.md` first: eight features every version keeps, on Windows, macOS and iOS.
