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
}

/** Deletes the user's score and review of a trail, once they confirm. */
export function DeleteRankingButton({ trail, onDeleted, label = 'Delete my ranking and review' }: Props) {
  const { api } = useAuth();
  const [isDeleting, setIsDeleting] = useState(false);
  // State updates too late to stop a fast double tap from asking twice
  const isAsking = useRef(false);

  const remove = async () => {
    if (isAsking.current) return;
    isAsking.current = true;
    try {
      const isSure = await confirm(
        'Delete your ranking?',
        `Your score and review of ${trail.name} will be deleted. This can't be undone. Your hike stays logged, so you can rank it again.`,
        'Delete'
      );
      if (!isSure) return;
      setIsDeleting(true);
      await api(`/ranking/route/${trail.id}`, { method: 'DELETE' });
      onDeleted();
    } catch (e: any) {
      notify("Couldn't delete your ranking", e.message);
    } finally {
      isAsking.current = false;
      setIsDeleting(false);
    }
  };

  return (
    <TouchableOpacity
      style={[styles.button, isDeleting && { opacity: 0.5 }]}
      onPress={remove}
      disabled={isDeleting}
      accessibilityRole="button"
      accessibilityLabel="Delete my ranking and review"
    >
      <Text style={styles.text}>{label}</Text>
    </TouchableOpacity>
  );
}

const styles = StyleSheet.create({
  button: { minHeight: 44, alignSelf: 'center', justifyContent: 'center', paddingHorizontal: 12 },
  text: { color: Colors.error, fontSize: 15, fontWeight: '600' },
});
