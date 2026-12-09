# Signing key for Oracle on Android

Android only installs an update when it is signed with the same key as the copy on the phone.
`oracle-release.jks` is that key (password `oracle-android-public`). It is in the repository on
purpose so that the release build on GitHub Actions can always sign the app, with no secrets to
set up. Because it is public, it proves nothing about who built an APK: **install Oracle only from
this repository's GitHub releases or from the app's own update** (which checks every download
against the release's SHA-256 sums before installing it).

To use a private key instead, add two repository secrets (Settings → Secrets and variables →
Actions): `ORACLE_KEYSTORE_BASE64` (the keystore file, base64) and `ORACLE_KEYSTORE_PASSWORD`. The
workflow then signs with that key. Phones that have the app signed with the old key must uninstall
it once and install the new one (their chats live on the PC, so nothing is lost).
