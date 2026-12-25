import React, { useEffect, useState } from 'react';
import { StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import { Colors } from '../constants/Colors';
import { Radius, Spacing } from '../constants/Layout';
import { useAuth } from '../context/AuthContext';
import { LoadError } from './LoadError';
import { LoadingBar } from './LoadingBar';
import { peopleStyles } from './People';
import { sheetStyles } from './Sheet';

export type WaitingKind = 'proposals' | 'approaches' | 'ends' | 'official';

const KINDS: [WaitingKind, string][] = [
  ['proposals', 'new name'],
  ['approaches', 'trail start'],
  ['ends', 'trail end'],
  ['official', 'official map'],
];
// Of each kind. Every match comes with its lines, so not all of them
const SHOWN = 10;

export interface Match {
  kind: WaitingKind;
  label: string;
  item: { name: string };
}

/** The waiting items whose names have `query` in them, of all four kinds. */
export function WaitingMatches({ query, onPick }: { query: string; onPick: (match: Match) => void }) {
  const { api } = useAuth();
  const [found, setFound] = useState<{ query: string; total: number; matches: Match[] } | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const [tries, setTries] = useState(0);

  useEffect(() => {
    let isCurrent = true;
    setFailed(null);
    // Waits for a pause in the typing
    const timer = setTimeout(() => {
      Promise.all(
        KINDS.map(([kind]) => api<{ total: number; items: { name: string }[] }>(`/admin/${kind}`, { query: { q: query, limit: SHOWN } }))
      )
        .then((answers) => {
          if (!isCurrent) return;
          setFound({
            query,
            total: answers.reduce((sum, { total }) => sum + total, 0),
            matches: answers.flatMap(({ items }, i) => items.map((item) => ({ kind: KINDS[i][0], label: KINDS[i][1], item }))),
          });
        })
        .catch(() => isCurrent && setFailed(query));
    }, 300);
    return () => {
      isCurrent = false;
      clearTimeout(timer);
    };
  }, [api, query, tries]);

  if (failed === query) return <LoadError message="Couldn't search." onRetry={() => setTries(tries + 1)} />;
  if (found?.query !== query) return <LoadingBar style={styles.loading} />;
  if (!found.matches.length) return <Text style={peopleStyles.emptyText}>Nothing waiting has that name.</Text>;

  return (
    <View>
      {found.matches.map((match, i) => (
        <TouchableOpacity key={`${match.kind}-${i}`} style={styles.row} onPress={() => onPick(match)} accessibilityRole="button">
          <Text style={styles.name}>{match.item.name}</Text>
          <Text style={styles.kind}>{match.label}</Text>
        </TouchableOpacity>
      ))}
      {found.total > found.matches.length && <Text style={sheetStyles.sub}>{found.total} match. Type more of the name to narrow them down.</Text>}
    </View>
  );
}

const styles = StyleSheet.create({
  loading: { marginTop: Spacing.section },
  row: { minHeight: 48, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 12, paddingVertical: 10, paddingHorizontal: 12, marginBottom: 8, borderWidth: 1, borderColor: Colors.border, borderRadius: Radius.control },
  name: { flex: 1, color: Colors.text, fontSize: 16 },
  kind: { color: Colors.textSecondary, fontSize: 13 },
});
