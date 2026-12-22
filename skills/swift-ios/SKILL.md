---
name: swift-ios
description: SwiftUI: Xcode project, simulator, build, test
---

# iOS app (SwiftUI)

## Project

- Xcode: File > New > Project > iOS App (SwiftUI, Swift). Or generate
  with `xcodegen` from `project.yml` for a repo-friendly setup.
- Entry: `@main struct App: App { var body: some Scene { WindowGroup {
  ContentView() } } }`.
- Views: `@State`, `@Binding`, `@Observable` models; `NavigationStack`
  + `navigationDestination`; `.task {}` for async load.

## Build and run from CLI

```
xcodebuild -scheme App -destination 'platform=iOS Simulator,name=iPhone 15' \
  -derivedDataPath build build
xcrun simctl boot "iPhone 15"; open -a Simulator
xcrun simctl install booted build/Build/Products/Debug-iphonesimulator/App.app
xcrun simctl launch booted com.example.app
```

- Logs: `xcrun simctl spawn booted log stream --predicate 'process == "App"'`.

## Data and network

- `URLSession` async/await + `Codable`; Keychain for tokens;
  `UserDefaults` for settings.
- Info.plist keys: ATS exceptions only when needed, camera/mic usage
  strings.

## Release

- Archive (Product > Archive); signing via a team + provisioning
  profile; `xcodebuild -exportArchive` with an ExportOptions plist.

## Output

App launched in the simulator with the screen and log you expect.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Done means the Output section above is filled from real command output, not
  summarised.
