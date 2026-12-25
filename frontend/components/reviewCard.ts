import { StyleSheet } from 'react-native';
import { Colors } from '../constants/Colors';
import { Radius, Spacing } from '../constants/Layout';

/** The card an admin answers one question on. */
export const reviewCard = StyleSheet.create({
  card: { padding: Spacing.card, borderWidth: 1, borderColor: Colors.border, borderRadius: Radius.card, backgroundColor: Colors.surface },
  name: { fontSize: 20, fontWeight: '600', color: Colors.text, marginBottom: 4 },
  about: { fontSize: 14, lineHeight: 20, color: Colors.textSecondary, marginBottom: 16 },
});
