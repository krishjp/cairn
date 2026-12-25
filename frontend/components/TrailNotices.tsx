import React, { useState } from 'react';
import { Linking, StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { Colors } from '../constants/Colors';
import { noticeSource, noticeTitle, TrailNotice } from '../lib/notices';

/**
 * What to know before hiking a trail, each with the official page it comes from. Permits
 * and cautions wait behind one "See alerts" line. A closure keeps a line of its own, so
 * nobody misses it. `isOpen` shows everything.
 */
export function TrailNotices({ notices, isOpen = false }: { notices: TrailNotice[]; isOpen?: boolean }) {
  if (notices.length === 0) return null;
  const closures = notices.filter((notice) => notice.kind === 'closure');
  const alerts = notices.filter((notice) => notice.kind !== 'closure');
  return (
    <View style={styles.list}>
      {closures.map((notice) => (
        <Fold key={notice.id} title={noticeTitle(notice)} icon="close-circle-outline" isOpen={isOpen}>
          <Details notice={notice} />
        </Fold>
      ))}
      {alerts.length > 0 && (
        <Fold title="See alerts" isOpen={isOpen}>
          {alerts.map((notice) => <Details key={notice.id} notice={notice} title={noticeTitle(notice)} />)}
        </Fold>
      )}
    </View>
  );
}

interface FoldProps {
  title: string;
  icon?: React.ComponentProps<typeof Ionicons>['name'];
  isOpen: boolean;
  children: React.ReactNode;
}

/** A line with an arrow, which turns down to show what is under it. */
function Fold({ title, icon, isOpen, children }: FoldProps) {
  const [isShown, setIsShown] = useState(isOpen);
  return (
    <View>
      <TouchableOpacity
        style={styles.header}
        onPress={() => setIsShown(!isShown)}
        accessibilityRole="button"
        accessibilityState={{ expanded: isShown }}
        aria-expanded={isShown}
      >
        {icon && <Ionicons name={icon} size={18} color={Colors.text} aria-hidden />}
        <Text style={styles.title}>{title}</Text>
        <Ionicons name={isShown ? 'chevron-down' : 'chevron-forward'} size={16} color={Colors.textSecondary} aria-hidden />
      </TouchableOpacity>
      {isShown && children}
    </View>
  );
}

function Details({ notice, title }: { notice: TrailNotice; title?: string }) {
  return (
    <View style={styles.details}>
      {title && <Text style={styles.heading} accessibilityRole="header">{title}</Text>}
      <Text style={styles.text}>{notice.text}</Text>
      <TouchableOpacity style={styles.source} onPress={() => Linking.openURL(notice.source_url)} accessibilityRole="link">
        <Text style={styles.sourceText}>{noticeSource(notice)}</Text>
      </TouchableOpacity>
    </View>
  );
}

const styles = StyleSheet.create({
  list: { marginBottom: 16 },
  header: { minHeight: 44, flexDirection: 'row', alignItems: 'center', gap: 6 },
  title: { flexShrink: 1, fontSize: 15, fontWeight: '600', color: Colors.text },
  details: { paddingTop: 4 },
  heading: { fontSize: 14, fontWeight: '600', color: Colors.text, marginBottom: 2 },
  text: { fontSize: 14, lineHeight: 21, color: Colors.textSecondary },
  source: { minHeight: 44, justifyContent: 'center', paddingVertical: 8 },
  sourceText: { fontSize: 13, color: Colors.primary },
});
