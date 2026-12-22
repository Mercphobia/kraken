---
name: android-kotlin
description: Kotlin+Compose: gradle, emulator, logcat, APK
---

# Android app (Kotlin + Compose)

## Project

- Gradle Kotlin DSL: `settings.gradle.kts`, `app/build.gradle.kts` with
  `compileSdk`, `minSdk 24`, `compose = true`; dependencies via
  `plugins { id("com.android.application") ... }`.
- Activity: `ComponentActivity` + `setContent { App() }`;
  `@Composable` functions; state with `remember { mutableStateOf }` or
  `ViewModel` + `collectAsStateWithLifecycle`.
- Navigation: `androidx.navigation:navigation-compose`; `NavHost` +
  `composable("route")`.

## Run and debug

- `./gradlew installDebug`; emulator: `emulator -avd Pixel_7` (or
  `adb devices` for a device); `adb shell am start -n pkg/.MainActivity`.
- Logs: `adb logcat --pid=$(adb shell pidof -s pkg)` or filter by tag.
- Rebuild fast: `./gradlew :app:assembleDebug`; APK at
  `app/build/outputs/apk/debug/app-debug.apk`.

## Data and network

- Room for local DB (`@Database`, DAO); DataStore for settings.
- Retrofit + OkHttp + kotlinx.serialization; interceptor for the token.
- Permissions in the manifest + runtime `rememberLauncherForActivityResult`.

## Release

- `./gradlew bundleRelease` (AAB) with a signing config from env; keep
  the keystore out of git.

## Output

APK installed and running with a log line proving the flow.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Done means the Output section above is filled from real command output, not
  summarised.
