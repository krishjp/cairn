import { Stack } from 'expo-router';
import { useAuth } from '../../context/AuthContext';
import { Redirect } from 'expo-router';

export default function AppLayout() {
  const { user, isLoading } = useAuth();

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
    >
      <Stack.Screen name="dashboard" />
      <Stack.Screen name="settings" />
      <Stack.Screen name="ranking" />
      <Stack.Screen name="following" />
      <Stack.Screen name="followers" />
      <Stack.Screen name="requests" />
      <Stack.Screen name="find_friends" />
      <Stack.Screen name="new_routes" />
      <Stack.Screen name="hike/[id]" />
    </Stack>
  );
}
