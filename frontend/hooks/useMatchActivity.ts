import { useCallback } from 'react';
import { router } from 'expo-router';
import { useAuth } from '../context/AuthContext';
import { pickedName, Range } from '../lib/sections';

/** Links a recorded hike to the trail or section it follows, then goes on to ranking it. */
export function useMatchActivity() {
  const { api } = useAuth();

  /** The section Ometto suggested for this activity, or another stretch of the same trail. */
  const acceptSection = useCallback(
    async (activityId: string, range?: Range) => {
      const { route_id } = await api<{ route_id: number }>(`/activities/${activityId}/section`, {
        method: 'POST',
        body: range && { start_m: range.start_m, end_m: range.end_m, name: pickedName(range) },
      });
      router.push(`/ranking?fixed_id=${route_id}&activity_id=${activityId}&logged=1`);
    },
    [api]
  );

  const matchTo = useCallback(
    async (activityId: string, routeId: number) => {
      await api('/strava/promote', { method: 'POST', query: { activity_id: activityId, route_id: routeId } });
      router.push(`/ranking?fixed_id=${routeId}&activity_id=${activityId}&logged=1`);
    },
    [api]
  );

  /** Several of the trails one hike went along. The rest wait under "Rank your next hike". */
  const chooseTrails = useCallback(
    async (activityId: string, trailIds: number[]) => {
      const { route_ids } = await api<{ route_ids: number[] }>(`/activities/${activityId}/trails`, {
        method: 'POST',
        body: { trail_ids: trailIds },
      });
      router.push(`/ranking?fixed_id=${route_ids[0]}&activity_id=${activityId}&logged=1`);
    },
    [api]
  );

  /** The route isn't on a known trail, so its hiker names it and an admin approves that. */
  const proposeRoute = useCallback(
    (activityId: string, name: string, estimateId?: string) =>
      api<void>(`/activities/${activityId}/proposal`, { method: 'PUT', body: { name, estimate_id: estimateId } }),
    [api]
  );
  const withdrawRoute = useCallback(
    (activityId: string) => api<void>(`/activities/${activityId}/proposal`, { method: 'DELETE' }),
    [api]
  );

  return { acceptSection, matchTo, chooseTrails, proposeRoute, withdrawRoute };
}

