import React, { useEffect, useState } from 'react';
import { StyleSheet, Text, TextInput } from 'react-native';
import { Colors } from '../constants/Colors';
import { Radius } from '../constants/Layout';
import { useAuth } from '../context/AuthContext';
import { useFocusBorder } from '../hooks/useFocusBorder';
import type { RouteProposal } from '../lib/sections';
import type { LinePoint } from '../lib/trailMap';
import { LineMap } from './LineMap';
import { SheetButton } from './Sheet';

/** The shortest and longest names the server takes. */
const MIN_LENGTH = 3;
const MAX_LENGTH = 100;

/** The route with a gap in the recording filled in from mapped paths. */
interface Preview {
  line?: LinePoint[];
  estimate: { id: string; start_m: number; end_m: number } | null;
}

interface Props {
  activityId: string;
  proposal: RouteProposal | null;
  disabled: boolean;
  onSend: (name: string, estimateId?: string) => void;
  onWithdraw: () => void;
}

/** Names the route of a hike that isn't on a known trail. */
export function NameRoute({ activityId, proposal, disabled, onSend, onWithdraw }: Props) {
  const { api } = useAuth();
  const [name, setName] = useState(proposal?.name ?? '');
  const { focusStyle, focusProps } = useFocusBorder();
  const isPending = proposal?.status === 'pending';
  const [preview, setPreview] = useState<Preview | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  // Not ready until it is known whether there is an estimate to look at first
  const isReady = preview !== null && name.trim().length >= MIN_LENGTH && !(isPending && name.trim() === proposal.name);
  const estimate = preview?.estimate;
  const send = () => onSend(name.trim(), estimate?.id);

  useEffect(() => {
    let isCurrent = true;
    api<Preview>(`/activities/${activityId}/proposal/preview`)
      .then((found) => isCurrent && setPreview(found))
      .catch((e) => isCurrent && setProblem(e.message));
    return () => {
      isCurrent = false;
    };
  }, [api, activityId]);

  return (
    <>
      <Text style={styles.text}>
        We'll check the name before adding the route for everyone, and may change it slightly. You can rank it after that.
      </Text>
      <Text style={styles.text}>
        The first and last tenth of a mile are left off, so nobody sees exactly where you started. Your own hike keeps its full track.
      </Text>
      {problem && (
        <Text style={styles.problem} accessibilityRole="alert">
          {problem}
        </Text>
      )}
      {estimate && preview?.line && (
        <>
          <Text style={styles.text}>
            Your recording stopped for a while. The highlighted stretch is a guess from mapped paths. Send this only if that is the way you went.
          </Text>
          <LineMap line={preview.line} part={[estimate.start_m, estimate.end_m]} height={220} />
        </>
      )}
      <TextInput
        style={[styles.input, focusStyle, { outlineStyle: 'none' } as any]}
        {...focusProps}
        value={name}
        onChangeText={setName}
        placeholder="Like Bommer Ridge and Boat loop"
        placeholderTextColor={Colors.textSecondary}
        maxLength={MAX_LENGTH}
        accessibilityLabel="Route name"
        onSubmitEditing={() => isReady && !disabled && send()}
      />
      <SheetButton label={isPending ? 'Change the name' : estimate ? "That's my way, send it" : 'Send for approval'} onPress={send} disabled={disabled || !isReady} />
      {isPending && <SheetButton quiet label="Take it back" onPress={onWithdraw} disabled={disabled} />}
    </>
  );
}

const styles = StyleSheet.create({
  text: { color: Colors.text, fontSize: 14, lineHeight: 21, marginBottom: 12 },
  problem: { color: Colors.text, fontSize: 14, lineHeight: 21, marginBottom: 12, fontWeight: '600' },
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
