const { withPodfile } = require('expo/config-plugins');

// Xcode 27 refuses to build pods that target iOS below 15. One of react-native-svg's targets still
// says 12.4, so raise any such pod to the app's own minimum. Remove once every pod is up to date.
const FIX = `
    app_target = podfile_properties['ios.deploymentTarget'] || '15.1'
    installer.pods_project.targets.each do |target|
      target.build_configurations.each do |build|
        pod_target = build.build_settings['IPHONEOS_DEPLOYMENT_TARGET']
        if pod_target && Gem::Version.new(pod_target) < Gem::Version.new(app_target)
          build.build_settings['IPHONEOS_DEPLOYMENT_TARGET'] = app_target
        end
      end
    end
`;
const ANCHOR = 'post_install do |installer|\n';

module.exports = (config) =>
  withPodfile(config, (config) => {
    const { contents } = config.modResults;
    if (contents.includes(FIX)) return config;
    if (!contents.includes(ANCHOR)) throw new Error('withPodDeploymentTarget: no post_install block in the Podfile');
    config.modResults.contents = contents.replace(ANCHOR, ANCHOR + FIX.slice(1) + '\n');
    return config;
  });
