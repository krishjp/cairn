import React from 'react';
import { StyleSheet, TouchableOpacity, View } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { Colors } from '../constants/Colors';
import { Radius } from '../constants/Layout';

/** For zooming a map without pinching. */
export function ZoomButtons({ onZoom }: { onZoom: (levels: 1 | -1) => void }) {
  return (
    <View style={styles.buttons}>
      <TouchableOpacity style={styles.button} onPress={() => onZoom(1)} accessibilityRole="button" accessibilityLabel="Zoom in">
        <Ionicons name="add" size={22} color={Colors.text} />
      </TouchableOpacity>
      <TouchableOpacity style={styles.button} onPress={() => onZoom(-1)} accessibilityRole="button" accessibilityLabel="Zoom out">
        <Ionicons name="remove" size={22} color={Colors.text} />
      </TouchableOpacity>
    </View>
  );
}

const styles = StyleSheet.create({
  buttons: { position: 'absolute', top: 8, right: 8, gap: 4 },
  button: { width: 44, height: 44, borderRadius: Radius.control, alignItems: 'center', justifyContent: 'center', backgroundColor: Colors.background, borderWidth: 1, borderColor: Colors.border },
});
