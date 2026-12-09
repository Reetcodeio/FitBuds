const {
  withGradleProperties,
  withAppBuildGradle,
} = require("expo/config-plugins");

module.exports = function withDeviceSettings(config) {
  config = withGradleProperties(config, (conf) => {
    const props = conf.modResults;
    const previous = props.find(
      (p) => p.type === "property" && p.key === "android.minSdkVersion",
    );
    if (previous)
      previous.value = String(Math.max(Number(previous.value) || 26, 26));
    else
      props.push({
        type: "property",
        key: "android.minSdkVersion",
        value: "26",
      });
    return conf;
  });
  return withAppBuildGradle(config, (conf) => {
    conf.modResults.contents = conf.modResults.contents.replace(
      /minSdkVersion\s+rootProject\.ext\.minSdkVersion\b/,
      "minSdkVersion Math.max(rootProject.ext.minSdkVersion as int, 26)",
    );
    return conf;
  });
};
