import { Stack } from 'expo-router';
import * as SplashScreen from 'expo-splash-screen';
import { StatusBar } from 'expo-status-bar';
import { SafeAreaProvider } from 'react-native-safe-area-context';
import { OfflineNote } from '../components/OfflineNote';
import { ResumeRecording } from '../components/ResumeRecording';
import { ResumeSaves } from '../components/ResumeSaves';
import { SendQueued } from '../components/SendQueued';
import { Colors } from '../constants/Colors';
import { AuthProvider } from '../context/AuthContext';
// The background location task has to be defined as soon as the app starts, whichever screen opens
import '../lib/recorder/task';

// The launch logo stays until the first screen is drawn, then fades into it
SplashScreen.setOptions({ fade: true, duration: 300 });

export default function RootLayout() {
  return (
    <AuthProvider>
      <SafeAreaProvider>
        <StatusBar style="light" />
        <ResumeRecording />
        <SendQueued />
        <ResumeSaves />
        <Stack
          screenOptions={{
            headerStyle: {
              backgroundColor: Colors.background,
            },
            headerTintColor: Colors.text,
            headerTitleStyle: {
              fontWeight: 'bold',
            },
            contentStyle: {
              backgroundColor: Colors.background,
            },
          }}
        >
          <Stack.Screen name="index" options={{ headerShown: false }} />
          <Stack.Screen name="auth/email" options={{ headerShown: false }} />
          <Stack.Screen name="record" options={{ headerShown: false }} />
          <Stack.Screen name="auth/strava" options={{ title: 'Connect Strava' }} />
          <Stack.Screen name="privacy" options={{ headerShown: false }} />
          <Stack.Screen name="terms" options={{ headerShown: false }} />
          <Stack.Screen name="(app)" options={{ headerShown: false }} />
        </Stack>
        <OfflineNote />
      </SafeAreaProvider>
    </AuthProvider>
  );
}
