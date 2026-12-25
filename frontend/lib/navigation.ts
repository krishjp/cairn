import { router } from 'expo-router';

/** Go back, or to the dashboard when there is no history (e.g. a reloaded or shared link). */
export function goBack() {
  if (router.canGoBack()) router.back();
  else router.replace('/dashboard');
}
