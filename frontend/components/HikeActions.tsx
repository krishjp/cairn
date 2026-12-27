import React from 'react';
import { router } from 'expo-router';
import { useAuth } from '../context/AuthContext';
import { useDeleteHike } from '../hooks/useDeleteHike';
import { notify } from '../lib/dialogs';
import { pickPhotos } from '../lib/media';
import { addUploads, useUploads } from '../lib/photoQueue';
import { useDeleteRanking } from './DeleteRankingButton';
import { useModerationItems } from './Moderation';
import { MoreMenu } from './MoreMenu';
import { TrailAction, TrailActions } from './TrailActions';

/** The server's limit for one review. */
const MAX_PHOTOS = 10;

interface Props {
  activityId: string;
  hike: {
    trail: { id: number; name: string };
    is_mine: boolean;
    hiker: string | null;
    hiker_id: string;
    is_ranked: boolean;
    is_reviewed: boolean;
    photos?: unknown[];
  };
  onEditHike: () => void;
  onChanged: () => void;
}

const leave = () => (router.canGoBack() ? router.back() : router.replace('/dashboard'));

/** A hike page's bar, built from the same buttons as a trail's. */
export function HikeActions({ activityId, hike, onEditHike, onChanged }: Props) {
  const { user } = useAuth();
  const waiting = useUploads(user?.id).filter((each) => each.activityId === activityId);
  const { remove } = useDeleteRanking(hike.trail, onChanged, activityId);
  const deleteHike = useDeleteHike(leave);
  const moderation = useModerationItems();
  const room = MAX_PHOTOS - (hike.photos?.length ?? 0) - waiting.length;
  const openTrail = () => router.push(`/route/${hike.trail.id}`);

  const addPhotos = async () => {
    try {
      const picked = await pickPhotos(room);
      if (picked.length && user) addUploads(user.id, picked, activityId);
    } catch {
      notify("Couldn't add those photos", 'Please try again.');
    }
  };

  if (!hike.is_mine) {
    return (
      <TrailActions>
        <MoreMenu
          isInBar
          title="more"
          items={moderation({ userId: hike.hiker_id, name: hike.hiker ?? 'this hiker', activityId }, leave)}
        />
        <TrailAction icon="map-outline" label="See the trail" isMain onPress={openTrail} />
      </TrailActions>
    );
  }

  return (
    <TrailActions>
      <MoreMenu
        isInBar
        title="more"
        items={[
          { label: 'Edit date and time', onPress: onEditHike },
          { label: 'See the trail', onPress: openTrail },
          ...(hike.is_reviewed ? [{ label: 'Delete review', isDestructive: true, onPress: remove }] : []),
          { label: 'Delete hike', isDestructive: true, onPress: () => deleteHike(activityId) },
        ]}
      />
      {hike.is_reviewed && room > 0 && <TrailAction icon="camera-outline" label="Add photos" caption="Photos" onPress={addPhotos} />}
      <TrailAction
        icon={hike.is_reviewed ? 'create-outline' : 'star-outline'}
        label={hike.is_reviewed ? 'Edit review' : hike.is_ranked ? 'Review hike' : 'Rank hike'}
        isMain
        onPress={() => router.push(`/ranking?fixed_id=${hike.trail.id}&activity_id=${activityId}${hike.is_reviewed ? '&again=1' : ''}`)}
      />
    </TrailActions>
  );
}
