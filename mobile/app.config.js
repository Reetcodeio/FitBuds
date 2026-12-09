const name = process.env.APP_NAME || "fitbuds";
module.exports = {
  expo: {
    name,
    icon: "./assets/ios-icon.png",
    web: { favicon: "./assets/fitbuds-mark.png" },
    slug: "ai-calorie-tracker",
    scheme: "aicalorietracker",
    version: "0.1.0",
    orientation: "default",
    userInterfaceStyle: "automatic",
    ios: {
      icon: "./assets/ios-icon.png",
      entitlements: { "com.apple.developer.healthkit": true },
      infoPlist: {
        NSHealthShareUsageDescription: "Import steps and active energy for the diary date you select.",
        NSSpeechRecognitionUsageDescription: "Turn your spoken meal into food suggestions you can review.",
        NSLocalNetworkUsageDescription:
          "Connect to the diary and development tools on your Mac while testing on this iPhone.",
      },
      bundleIdentifier: "dev.aicalorietracker.mobile",
      supportsTablet: true,
      usesAppleSignIn: true,
    },
    android: { package: "dev.aicalorietracker.mobile" },
    plugins: [
      "./plugins/with-device-settings",
      [
        "expo-image-picker",
        {
          photosPermission: "Choose a food photo or a cooking video to analyze.",
          cameraPermission:
            "Photograph a dish, or record yourself cooking so the app can list the ingredients and their amounts.",
          microphonePermission:
            'Record your voice while cooking, such as "two tablespoons of ghee", so amounts are more accurate.',
        },
      ],
      [
        "expo-camera",
        {
          cameraPermission: "Scan the barcode on a package.",
          recordAudioAndroid: false,
        },
      ],
      "expo-secure-store",
      "expo-font",
      "expo-web-browser",
    ],
  },
};
