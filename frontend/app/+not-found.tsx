import React from 'react';
import { StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import { router, Stack } from 'expo-router';
import { Screen } from '../components/Screen';
import { Colors } from '../constants/Colors';
import { Radius } from '../constants/Layout';
import { usePageTitle } from '../hooks/usePageTitle';

export default function NotFoundScreen() {
  usePageTitle('Not found');
  return (
    <Screen>
      <Stack.Screen options={{ headerShown: false, title: 'Not found' }} />
      <View style={styles.centered}>
        <Text style={styles.text}>There's nothing at this address.</Text>
        <TouchableOpacity onPress={() => router.replace('/')} style={styles.button} accessibilityRole="button">
          <Text style={styles.buttonText}>Go to Ometto</Text>
        </TouchableOpacity>
      </View>
    </Screen>
  );
}

const styles = StyleSheet.create({
  centered: { flex: 1, justifyContent: 'center', alignItems: 'center', padding: 24 },
  text: { color: Colors.text, fontSize: 16, marginBottom: 20, textAlign: 'center' },
  button: { minHeight: 48, justifyContent: 'center', paddingHorizontal: 24, borderRadius: Radius.control, backgroundColor: Colors.primary },
  buttonText: { color: Colors.onPrimary, fontWeight: '600' },
});
