import React, { useState } from 'react';
import { StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import { Colors } from '../constants/Colors';
import { Radius } from '../constants/Layout';
import { draftProblem, KINDS, NoticeDraft, toFields } from '../lib/notices';
import { ReviewField } from './ReviewField';
import { SheetButton, sheetStyles } from './Sheet';

interface Props {
  initial: NoticeDraft;
  /** Off for a closure from a park, which keeps the park's link. */
  hasLink?: boolean;
  label: string;
  /** Sends it, and throws if that failed. */
  onSave: (fields: ReturnType<typeof toFields>) => Promise<void>;
  isBusy: boolean;
  /** Other buttons, under the one that saves. */
  children?: React.ReactNode;
}

/** What an admin writes for hikers to read on a trail's page. */
export function NoticeForm({ initial, hasLink = true, label, onSave, isBusy, children }: Props) {
  const [draft, setDraft] = useState(initial);
  const [error, setError] = useState<string | null>(null);
  const change = (field: keyof NoticeDraft) => (value: string) => setDraft((old) => ({ ...old, [field]: value }));

  const save = async () => {
    const problem = draftProblem(draft);
    setError(problem);
    if (problem) return;
    try {
      await onSave(toFields(draft));
    } catch (e: any) {
      setError(e.message);
    }
  };

  return (
    <>
      <Text style={styles.label}>For a closed part of a trail, pick “Take care”</Text>
      <View accessibilityRole="radiogroup" accessibilityLabel="Kind of notice" style={styles.kinds}>
        {KINDS.map(({ kind, label: name }) => {
          const isChosen = draft.kind === kind;
          return (
            <TouchableOpacity
              key={kind}
              style={[styles.kind, isChosen && styles.kindChosen]}
              onPress={() => change('kind')(kind)}
              disabled={isBusy}
              accessibilityRole="radio"
              accessibilityState={{ checked: isChosen }}
              aria-checked={isChosen}
            >
              <Text style={[styles.kindText, isChosen && styles.kindTextChosen]}>{name}</Text>
            </TouchableOpacity>
          );
        })}
      </View>
      <ReviewField label="Text hikers will read" value={draft.text} onChange={change('text')} maxLength={300} isLong />
      {hasLink && <ReviewField label="Link to the official page" value={draft.source_url} onChange={change('source_url')} maxLength={500} placeholder="Paste its https:// address" isPlain />}
      <ReviewField label="First day at the trail (optional)" value={draft.start_on} onChange={change('start_on')} maxLength={10} placeholder="Like 2027-05-28" isPlain />
      <ReviewField label="Last day at the trail (optional)" value={draft.end_on} onChange={change('end_on')} maxLength={10} placeholder="Like 2027-10-12" isPlain />
      {error && <Text style={sheetStyles.error} accessibilityRole="alert">{error}</Text>}
      <SheetButton label={label} onPress={save} disabled={isBusy} />
      {children}
    </>
  );
}

const styles = StyleSheet.create({
  label: { fontSize: 13, color: Colors.textSecondary, marginBottom: 8 },
  kinds: { flexDirection: 'row', gap: 8, marginBottom: 16 },
  kind: { flex: 1, minHeight: 48, paddingHorizontal: 8, alignItems: 'center', justifyContent: 'center', borderWidth: 1, borderColor: Colors.border, borderRadius: Radius.control },
  kindChosen: { borderColor: Colors.primary, backgroundColor: Colors.surfaceSecondary },
  kindText: { fontSize: 14, color: Colors.textSecondary, textAlign: 'center' },
  kindTextChosen: { color: Colors.text, fontWeight: '600' },
});
