import React, { useCallback, useState } from 'react';
import { View } from 'react-native';
import { useAuth } from '../context/AuthContext';
import { useOneAtATime } from '../hooks/useOneAtATime';
import { notify } from '../lib/dialogs';
import { peopleStyles, PersonRow, SmallButton } from './People';

export interface Follower {
  id: string;
  display_name: string | null;
  username: string;
  avatar?: string | null;
}

/** Those whose request was approved and who aren't followed yet, newer and older. */
export function useFollowBacks() {
  const { api } = useAuth();
  const [recent, setRecent] = useState<Follower[]>([]);
  const [earlier, setEarlier] = useState<Follower[]>([]);

  const loadFollowBacks = useCallback(
    () =>
      api<{ recent: Follower[]; earlier: Follower[] }>('/users/follow-backs').then((found) => {
        setRecent(found.recent);
        setEarlier(found.earlier);
      }),
    [api]
  );

  /** A private account gets a request, which then shows with the others sent. */
  const followBack = useCallback(
    async (id: string) => {
      try {
        const { status } = await api<{ status: string }>(`/users/follow/${id}`, { method: 'POST' });
        // Their account is private, so this isn't following yet
        if (status === 'pending') notify('Request sent', "You'll follow them once they approve it.");
        const others = (list: Follower[]) => list.filter((each) => each.id !== id);
        setRecent(others);
        setEarlier(others);
      } catch (e: any) {
        notify("Couldn't follow them", e.message);
      }
    },
    [api]
  );

  return { recent, earlier, loadFollowBacks, followBack };
}

export function FollowBackRows({ people, onFollow }: { people: Follower[]; onFollow: (id: string) => Promise<unknown> }) {
  const { isBusy, run } = useOneAtATime();
  return (
    <View style={peopleStyles.card}>
      {people.map((person) => (
        <PersonRow key={person.id} userId={person.id} name={person.display_name} username={person.username} picture={person.avatar}>
          <SmallButton label="Follow back" variant="primary" onPress={() => !isBusy && run(async () => { await onFollow(person.id); })} />
        </PersonRow>
      ))}
    </View>
  );
}
