import React, { useRef, useState } from 'react';
import { StyleSheet, Text, TouchableOpacity } from 'react-native';
import { Colors } from '../constants/Colors';
import { useAuth } from '../context/AuthContext';
import { confirm, notify } from '../lib/dialogs';

interface Props {
  trail: { id: number; name: string };
  onDeleted: () => void;
  /** Shorter, where it shares a line */
  label?: string;
  /** Deletes only the review of this hike, and leaves those of the others */
  hikeId?: string;
}

/** Deletes the user's score and reviews of a trail, or one hike's review, once they confirm. */
export function useDeleteRanking(trail: Props['trail'] | undefined, onDeleted: () => void, hikeId?: string) {
  const { api } = useAuth();
  const [isDeleting, setIsDeleting] = useState(false);
  // State updates too late to stop a fast double tap from asking twice
  const isAsking = useRef(false);

  const remove = async () => {
    if (!trail || isAsking.current) return;
    isAsking.current = true;
    try {
      const isSure = hikeId
        ? await confirm(
            'Delete this review?',
            `Only this hike's review of ${trail.name} will be deleted, and your score will come from the rest. If it is your only one, the trail is no longer ranked. This can't be undone.`,
            'Delete'
          )
        : await confirm(
            'Delete your ranking?',
            `Your score and every review of ${trail.name} will be deleted. This can't be undone. Your hikes stay logged, so you can rank it again.`,
            'Delete'
          );
      if (!isSure) return;
      setIsDeleting(true);
      await api(hikeId ? `/ranking/review/${hikeId}` : `/ranking/route/${trail.id}`, { method: 'DELETE' });
      onDeleted();
    } catch (e: any) {
      notify("Couldn't delete that", e.message);
    } finally {
      isAsking.current = false;
      setIsDeleting(false);
    }
  };

  return { remove, isDeleting };
}

export function DeleteRankingButton({ trail, onDeleted, label, hikeId }: Props) {
  const fullLabel = hikeId ? 'Delete this review' : 'Delete my ranking and reviews';
  const { remove, isDeleting } = useDeleteRanking(trail, onDeleted, hikeId);

  return (
    <TouchableOpacity
      style={[styles.button, isDeleting && { opacity: 0.5 }]}
      onPress={remove}
      disabled={isDeleting}
      accessibilityRole="button"
      accessibilityLabel={label ?? fullLabel}
    >
      <Text style={styles.text}>{label ?? fullLabel}</Text>
    </TouchableOpacity>
  );
}

const styles = StyleSheet.create({
  button: { minHeight: 44, alignSelf: 'center', justifyContent: 'center', paddingHorizontal: 12 },
  text: { color: Colors.error, fontSize: 15, fontWeight: '600' },
});
