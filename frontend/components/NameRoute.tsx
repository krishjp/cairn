import React, { useState } from 'react';
import { StyleSheet, Text, TextInput } from 'react-native';
import { Colors } from '../constants/Colors';
import { Radius } from '../constants/Layout';
import { useFocusBorder } from '../hooks/useFocusBorder';
import type { RouteProposal } from '../lib/sections';
import { SheetButton } from './Sheet';

/** The shortest and longest names the server takes. */
const MIN_LENGTH = 3;
const MAX_LENGTH = 100;

interface Props {
  proposal: RouteProposal | null;
  disabled: boolean;
  onSend: (name: string) => void;
  onWithdraw: () => void;
}

/** Names the route of a hike that isn't on a known trail. */
export function NameRoute({ proposal, disabled, onSend, onWithdraw }: Props) {
  const [name, setName] = useState(proposal?.name ?? '');
  const { focusStyle, focusProps } = useFocusBorder();
  const isPending = proposal?.status === 'pending';
  const isReady = name.trim().length >= MIN_LENGTH && !(isPending && name.trim() === proposal.name);

  return (
    <>
      <Text style={styles.text}>
        We'll check the name before adding the route for everyone, and may change it slightly. You can rank it after that.
      </Text>
      <Text style={styles.text}>
        The first and last tenth of a mile are left off, so nobody sees exactly where you started. Your own hike keeps its full track.
      </Text>
      <TextInput
        style={[styles.input, focusStyle, { outlineStyle: 'none' } as any]}
        {...focusProps}
        value={name}
        onChangeText={setName}
        placeholder="Like Bommer Ridge and Boat loop"
        placeholderTextColor={Colors.textSecondary}
        maxLength={MAX_LENGTH}
        accessibilityLabel="Route name"
        onSubmitEditing={() => isReady && !disabled && onSend(name.trim())}
      />
      <SheetButton label={isPending ? 'Change the name' : 'Send for approval'} onPress={() => onSend(name.trim())} disabled={disabled || !isReady} />
      {isPending && <SheetButton quiet label="Take it back" onPress={onWithdraw} disabled={disabled} />}
    </>
  );
}

const styles = StyleSheet.create({
  text: { color: Colors.text, fontSize: 14, lineHeight: 21, marginBottom: 12 },
  input: {
    minHeight: 48,
    marginTop: 4,
    marginBottom: 16,
    paddingHorizontal: 12,
    fontSize: 16,
    color: Colors.text,
    backgroundColor: Colors.surfaceSecondary,
    borderWidth: 1,
    borderColor: Colors.border,
    borderRadius: Radius.control,
  },
});
