[app]
title = Hokm Online
package.name = hokmonline
package.domain = org.hokmgame

source.dir = .
source.include_exts = py,png,jpg,kv,atlas

version = 0.1

requirements = python3,kivy==2.3.0,websocket-client

orientation = landscape
fullscreen = 1

icon.filename = %(source.dir)s/icon.png

[android]
# Minimum reasonable modern targets; adjust if Google Play requires newer.
android.api = 34
android.minapi = 24
android.ndk = 25b
android.archs = arm64-v8a, armeabi-v7a

# Needed so the app can reach your Hokm server over the network.
android.permissions = INTERNET

[buildozer]
log_level = 2
warn_on_root = 1
