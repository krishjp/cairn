import React from 'react';
import { Linking, StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { Colors } from '../constants/Colors';
import { Radius, Spacing } from '../constants/Layout';
import { noticeSource, noticeTitle, TrailNotice } from '../lib/notices';

const ICONS = { permit: 'document-text-outline', closure: 'close-circle-outline', caution: 'alert-circle-outline' } as const;

/** What to know before hiking a trail, each with the official page it comes from. */
export function TrailNotices({ notices }: { notices: TrailNotice[] }) {
  if (notices.length === 0) return null;
  return (
    <View style={styles.list}>
      {notices.map((notice) => (
        <View key={notice.id} style={styles.notice}>
          <Ionicons name={ICONS[notice.kind]} size={20} color={Colors.text} aria-hidden />
          <View style={styles.body}>
            <Text style={styles.title} accessibilityRole="header">{noticeTitle(notice)}</Text>
            <Text style={styles.text}>{notice.text}</Text>
            <TouchableOpacity style={styles.source} onPress={() => Linking.openURL(notice.source_url)} accessibilityRole="link">
              <Text style={styles.sourceText}>{noticeSource(notice)}</Text>
            </TouchableOpacity>
          </View>
        </View>
      ))}
    </View>
  );
}

const styles = StyleSheet.create({
  list: { gap: Spacing.gap, marginBottom: 24 },
  notice: { flexDirection: 'row', gap: 12, paddingTop: Spacing.card, paddingHorizontal: Spacing.card, borderWidth: 1, borderColor: Colors.border, borderRadius: Radius.card, backgroundColor: Colors.cardBackground },
  body: { flex: 1, minWidth: 0 },
  title: { fontSize: 15, fontWeight: '600', color: Colors.text },
  text: { fontSize: 14, lineHeight: 21, color: Colors.textSecondary, marginTop: 4 },
  source: { minHeight: 44, justifyContent: 'center', paddingVertical: 8 },
  sourceText: { fontSize: 13, color: Colors.primary },
});
