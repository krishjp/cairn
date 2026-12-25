import React, { useState } from 'react';
import { Linking, StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { Colors } from '../constants/Colors';
import { Radius, Spacing } from '../constants/Layout';
import { noticeSource, noticeTitle, TrailNotice } from '../lib/notices';

const ICONS = { permit: 'document-text-outline', closure: 'close-circle-outline', caution: 'alert-circle-outline' } as const;

/**
 * What to know before hiking a trail, each with the official page it comes from. Each
 * shows only its title until tapped, unless `isOpen`.
 */
export function TrailNotices({ notices, isOpen = false }: { notices: TrailNotice[]; isOpen?: boolean }) {
  if (notices.length === 0) return null;
  return (
    <View style={styles.list}>
      {notices.map((notice) => <Notice key={notice.id} notice={notice} isOpen={isOpen} />)}
    </View>
  );
}

function Notice({ notice, isOpen }: { notice: TrailNotice; isOpen: boolean }) {
  const [isShown, setIsShown] = useState(isOpen);
  return (
    <View style={styles.notice}>
      <TouchableOpacity
        style={styles.header}
        onPress={() => setIsShown(!isShown)}
        accessibilityRole="button"
        accessibilityState={{ expanded: isShown }}
        aria-expanded={isShown}
      >
        <Ionicons name={ICONS[notice.kind]} size={18} color={Colors.text} aria-hidden />
        <Text style={styles.title}>{noticeTitle(notice)}</Text>
        <Ionicons name={isShown ? 'chevron-up' : 'chevron-down'} size={16} color={Colors.textSecondary} aria-hidden />
      </TouchableOpacity>
      {isShown && (
        <View style={styles.body}>
          <Text style={styles.text}>{notice.text}</Text>
          <TouchableOpacity style={styles.source} onPress={() => Linking.openURL(notice.source_url)} accessibilityRole="link">
            <Text style={styles.sourceText}>{noticeSource(notice)}</Text>
          </TouchableOpacity>
        </View>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  list: { gap: Spacing.gap, marginBottom: 24 },
  notice: { paddingHorizontal: Spacing.card, borderWidth: 1, borderColor: Colors.border, borderRadius: Radius.card, backgroundColor: Colors.cardBackground },
  header: { minHeight: 44, paddingVertical: 8, flexDirection: 'row', alignItems: 'center', gap: 12 },
  body: { paddingLeft: 30 },
  title: { flex: 1, minWidth: 0, fontSize: 15, fontWeight: '600', color: Colors.text },
  text: { fontSize: 14, lineHeight: 21, color: Colors.textSecondary },
  source: { minHeight: 44, justifyContent: 'center', paddingVertical: 8 },
  sourceText: { fontSize: 13, color: Colors.primary },
});
