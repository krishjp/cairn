const { withAppDelegate, withInfoPlist } = require('expo/config-plugins');

// iOS 27 stops an app built with Xcode 27 as it opens unless its window belongs to a "scene".
// Expo handles that itself from SDK 58, so remove this when upgrading.
//
// React Native still starts in the AppDelegate: iOS can wake the app in the background to record a
// hike, and then no scene ever connects. The scene only takes over the window once there is one.
const SCENE_DELEGATE = `
class SceneDelegate: UIResponder, UIWindowSceneDelegate {
  private var appDelegate: AppDelegate? { UIApplication.shared.delegate as? AppDelegate }

  var window: UIWindow? {
    get { appDelegate?.window }
    set { appDelegate?.window = newValue }
  }

  func scene(
    _ scene: UIScene,
    willConnectTo session: UISceneSession,
    options connectionOptions: UIScene.ConnectionOptions
  ) {
    guard let windowScene = scene as? UIWindowScene else { return }
    window?.windowScene = windowScene
    window?.makeKeyAndVisible()
    // The link that opened the app comes here rather than in its launch options
    self.scene(scene, openURLContexts: connectionOptions.urlContexts)
    connectionOptions.userActivities.forEach { self.scene(scene, continue: $0) }
  }

  func scene(_ scene: UIScene, openURLContexts contexts: Set<UIOpenURLContext>) {
    for context in contexts {
      _ = appDelegate?.application(UIApplication.shared, open: context.url)
    }
  }

  func scene(_ scene: UIScene, continue userActivity: NSUserActivity) {
    _ = appDelegate?.application(UIApplication.shared, continue: userActivity) { _ in }
  }
}
`;

const withManifest = (config) =>
  withInfoPlist(config, (config) => {
    config.modResults.UIApplicationSceneManifest = {
      UIApplicationSupportsMultipleScenes: false,
      UISceneConfigurations: {
        UIWindowSceneSessionRoleApplication: [
          { UISceneConfigurationName: 'Default', UISceneDelegateClassName: '$(PRODUCT_MODULE_NAME).SceneDelegate' },
        ],
      },
    };
    return config;
  });

const withDelegate = (config) =>
  withAppDelegate(config, (config) => {
    const { contents, language } = config.modResults;
    if (contents.includes('class SceneDelegate')) return config;
    if (language !== 'swift' || !contents.includes('var window: UIWindow?')) {
      throw new Error('withSceneLifecycle: the AppDelegate is not the one this was written for');
    }
    config.modResults.contents = contents + SCENE_DELEGATE;
    return config;
  });

module.exports = (config) => withDelegate(withManifest(config));
