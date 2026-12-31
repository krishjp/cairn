import { Fragment } from 'react';
import { Stack } from 'expo-router';
import { useAuth } from '../../context/AuthContext';
import { usePhotoUploads } from '../../lib/photoQueue';
import { Redirect } from 'expo-router';

export default function AppLayout() {
  const { user, isLoading } = useAuth();
  usePhotoUploads();

  // Wait for the saved session, so a reload on a deep link doesn't bounce to the landing page
  if (isLoading) return null;

  // If the user is not authenticated, redirect to the landing page
  if (!user) {
    return <Redirect href="/" />;
  }

  return (
    <Stack
      screenOptions={{
        headerShown: false,
      }}
      // Another hiker gets new screens, so nothing loaded or still on its way for the last one shows
      screenLayout={({ children }) => <Fragment key={user.id}>{children}</Fragment>}
    >
      <Stack.Screen name="dashboard" />
      <Stack.Screen name="explore" />
      <Stack.Screen name="settings" />
      <Stack.Screen name="blocked" />
      <Stack.Screen name="reports" />
      <Stack.Screen name="credits" />
      <Stack.Screen name="intro" />
      <Stack.Screen name="ranking" />
      <Stack.Screen name="following" />
      <Stack.Screen name="followers" />
      <Stack.Screen name="requests" />
      <Stack.Screen name="earlier_followers" />
      <Stack.Screen name="find_friends" />
      <Stack.Screen name="new_routes" />
      <Stack.Screen name="trail_notices" />
      <Stack.Screen name="saved_trails" />
      <Stack.Screen name="want_to_hike" />
      <Stack.Screen name="hike/[id]" />
      <Stack.Screen name="user/[id]" />
    </Stack>
  );
}
