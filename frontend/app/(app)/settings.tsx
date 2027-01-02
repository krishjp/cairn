import React, { useEffect, useState } from 'react';
import { StyleSheet, Text, View, TouchableOpacity, ActivityIndicator, Switch, Linking } from 'react-native';
import { PageScroll } from '../../components/PageScroll';
import { useAuth } from '../../context/AuthContext';
import { CONTACT_EMAIL } from '../../constants/Legal';
import { useDataExport } from '../../hooks/useDataExport';
import { Colors } from '../../constants/Colors';
import { Ionicons } from '@expo/vector-icons';
import { router } from 'expo-router';
import { DeleteAccountSheet } from '../../components/DeleteAccountSheet';
import { LoadError } from '../../components/LoadError';
import { MapCredit } from '../../components/MapCredit';
import { PeopleHeader } from '../../components/People';
import { PoweredByStrava } from '../../components/PoweredByStrava';
import { STRAVA_ENABLED } from '../../lib/strava';
import { ProfilePicture } from '../../components/ProfilePicture';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { SCROLL_EDGES, Screen } from '../../components/Screen';
import { BUTTON_TEXT, Radius, Spacing } from '../../constants/Layout';
import { usePageTitle } from '../../hooks/usePageTitle';
import { useReloadWhenBack } from '../../hooks/useReloadWhenBack';
import { ApiError } from '../../lib/api';
import { confirm, notify } from '../../lib/dialogs';

/** Syncing and exporting read a lot, so they get longer than other calls. */
const SLOW_MS = 120_000;

/** A server from before this feature answers 404 or 405. */
const failureText = (e: any) =>
  e instanceof ApiError && (e.status === 404 || e.status === 405)
    ? "This Ometto server is older and can't do that yet. Nothing was changed."
    : e.message;

export default function Settings() {
  usePageTitle('Settings');
  const insets = useSafeAreaInsets();
  const { user, api, signOut, updateUser } = useAuth();
  const [isSyncing, setIsSyncing] = useState(false);
  const [ignoredActivities, setIgnoredActivities] = useState<any[]>([]);
  const [isLoadingIgnored, setIsLoadingIgnored] = useState(true);
  const [hasIgnoredError, setHasIgnoredError] = useState(false);
  const [isPrivate, setIsPrivate] = useState(user?.isPrivate ?? false);
  const dataExport = useDataExport();
  const [isDeleting, setIsDeleting] = useState(false);
  const [isChoosingSignOut, setIsChoosingSignOut] = useState(false);

  useEffect(() => {
    fetchIgnored();
  }, []);

  useReloadWhenBack(hasIgnoredError, () => fetchIgnored());

  const handleSync = async () => {
    setIsSyncing(true);
    try {
      const data = await api('/strava/sync', { method: 'POST', timeoutMs: SLOW_MS });
      // Suggested trails wait for the user to confirm them
      const { unmatched_activities } = await api('/ranking/personal-leaderboard', { query: { limit: 1 } });
      const partCount = unmatched_activities.filter((activity: any) => activity.suggestion).length;
      const summary = `Successfully synced ${data.synced} new activities.`;
      if (partCount > 0) {
        const hikes = partCount === 1 ? '1 hike looks' : `${partCount} hikes look`;
        notify('Sync Complete', `${summary} ${hikes} familiar. Confirm the trail in My Rankings.`);
        router.dismissTo('/dashboard?view=mylist');
      } else {
        notify('Sync Complete', summary);
      }
    } catch (error: any) {
      notify('Sync Failed', error.message);
    } finally {
      setIsSyncing(false);
    }
  };

  const connectStrava = () => router.push('/auth/strava?mode=link');

  const fetchIgnored = async () => {
    setIsLoadingIgnored(true);
    setHasIgnoredError(false);
    try {
      setIgnoredActivities(await api('/strava/ignored'));
    } catch (e) {
      console.error('Failed to load hidden activities:', e);
      setHasIgnoredError(true);
    } finally {
      setIsLoadingIgnored(false);
    }
  };

  const handleRestore = async (activityId: string) => {
    try {
      await api('/strava/restore', { method: 'POST', query: { activity_id: activityId } });
      setIgnoredActivities((prev) => prev.filter((act) => act.id !== activityId));
      notify('Restored', 'It is back in your hikes, with its review if it had one.');
    } catch (e: any) {
      notify('Restore Failed', e.message);
    }
  };

  const handleTogglePrivacy = async (newValue: boolean) => {
    const goesPublic = !newValue;
    if (
      goesPublic &&
      !(await confirm(
        'Make your account public?',
        'Any follow requests that are waiting will be approved, and anyone will be able to see your hikes.',
        'Make public'
      ))
    ) {
      return;
    }
    if (
      !goesPublic &&
      !(await confirm(
        'Make your account private?',
        "Followers you don't follow back will have to ask again, and won't see your friends-only rankings until you approve them. What you ranked for everyone stays public.",
        'Make private'
      ))
    ) {
      return;
    }
    setIsPrivate(newValue);
    try {
      const profile = await api('/users/me', { method: 'PATCH', body: { is_private: newValue } });
      updateUser(profile);
    } catch (error) {
      setIsPrivate(!newValue);
      notify('Error', 'Failed to update privacy settings.');
    }
  };

  const signOutEverywhere = async () => {
    const message = 'Every device and browser signed in to your account will be signed out, including this one.';
    if (!(await confirm('Sign out everywhere?', message, 'Sign out everywhere'))) return;
    try {
      await api('/auth/sign-out-everywhere', { method: 'POST' });
      signOut();
      router.replace('/');
    } catch (e: any) {
      notify("Couldn't sign out everywhere", failureText(e));
    }
  };

  const deleteAccount = async () => {
    try {
      await api('/users/me', { method: 'DELETE', body: { confirm: 'DELETE' } });
    } catch (e: any) {
      throw new Error(failureText(e));
    }
    setIsDeleting(false);
    signOut();
    router.replace('/');
    notify('Account deleted', 'Your account and everything in it has been removed.');
  };

  const signOutHere = () => {
    signOut();
    router.replace('/');
  };

  return (
    <Screen edges={SCROLL_EDGES}>
      <PageScroll contentContainerStyle={{ paddingBottom: insets.bottom + 40 }}>
        <PeopleHeader word="settings" definition="your account" />
        <View style={styles.content}>
        <View style={styles.section}>
          <Text style={styles.sectionTitle}>Account</Text>
          <ProfilePicture />
          <View style={styles.item}>
            <Text style={styles.itemLabel}>User</Text>
            <Text style={styles.itemValue}>{user?.name || 'Explorer'}</Text>
          </View>
          <View style={styles.item}>
            <Text style={styles.itemLabel}>Handle</Text>
            <Text style={styles.itemValue}>@{user?.username}</Text>
          </View>
          {user?.email && (
            <View style={styles.item}>
              <View>
                <Text style={styles.itemLabel}>Email</Text>
                <Text style={styles.itemSub}>Only you can see this.</Text>
              </View>
              <Text style={styles.itemValue}>{user.email}</Text>
            </View>
          )}
          {!!user?.signInMethods?.length && (
            <View style={styles.item}>
              <Text style={styles.itemLabel}>Sign in with</Text>
              <Text style={styles.itemValue}>{user.signInMethods.map((method) => method[0].toUpperCase() + method.slice(1)).join(', ')}</Text>
            </View>
          )}
          <View style={styles.item}>
            <View style={{ flex: 1 }}>
              <Text style={styles.itemLabel}>Private Account</Text>
              <Text style={styles.itemSub}>You approve who follows you, and new rankings start as friends only.</Text>
            </View>
            <Switch
              value={isPrivate}
              onValueChange={handleTogglePrivacy}
              trackColor={{ false: Colors.surfaceSecondary, true: Colors.primary }}
              thumbColor={Colors.text}
              ios_backgroundColor={Colors.surfaceSecondary}
              // React Native Web colours the thumb of a switch that is on separately
              {...({ activeThumbColor: Colors.text } as object)}
              accessibilityLabel="Private account"
            />
          </View>
        </View>

        {STRAVA_ENABLED && (
          <View style={styles.section}>
            <Text style={styles.sectionTitle}>Integrations</Text>
            <TouchableOpacity 
              style={styles.syncCard} 
              onPress={user?.stravaLinked ? handleSync : connectStrava}
              disabled={isSyncing}
              accessibilityRole="button"
              accessibilityLabel={user?.stravaLinked ? 'Sync with Strava' : 'Connect Strava'}
            >
              <View style={styles.syncLeft}>
                <View style={styles.stravaIcon}>
                  <Ionicons name="flash" size={20} color="white" aria-hidden />
                </View>
                <View style={{ flex: 1 }}>
                  <Text style={styles.syncTitle}>{user?.stravaLinked ? 'Strava Sync' : 'Connect Strava'}</Text>
                  <Text style={styles.syncSub}>
                    {user?.stravaLinked ? 'Pull latest hiking activities' : 'Optional: import the hikes you record there'}
                  </Text>
                </View>
              </View>
              {isSyncing ? (
                <ActivityIndicator color={Colors.primary} />
              ) : (
                <Ionicons name="chevron-forward" size={20} color={Colors.textSecondary} />
              )}
            </TouchableOpacity>
            {user?.stravaLinked && (
              <TouchableOpacity onPress={connectStrava} style={styles.reconnect} accessibilityRole="button">
                <Text style={styles.reconnectText}>Reconnect Strava</Text>
              </TouchableOpacity>
            )}
          </View>
        )}

        <View style={styles.section}>
          <Text style={styles.sectionTitle}>Hidden Activities</Text>
          {isLoadingIgnored ? (
            <ActivityIndicator color={Colors.primary} size="small" />
          ) : hasIgnoredError ? (
            <LoadError message="Couldn't load your hidden activities." onRetry={fetchIgnored} />
          ) : ignoredActivities.length === 0 ? (
            <Text style={styles.emptyText}>No hidden activities</Text>
          ) : (
            ignoredActivities.map(act => (
              <View key={act.id} style={styles.ignoredItem}>
                <View style={{ flex: 1 }}>
                  <Text style={styles.ignoredName}>{act.name}</Text>
                  <Text style={styles.ignoredDate}>{act.start_date ? new Date(act.start_date).toLocaleDateString() : 'No date'}</Text>
                </View>
                <TouchableOpacity
                  onPress={() => handleRestore(act.id)}
                  style={styles.restoreBtn}
                  accessibilityRole="button"
                  accessibilityLabel={`Restore ${act.name}`}
                >
                  <Text style={styles.restoreBtnText}>Restore</Text>
                </TouchableOpacity>
              </View>
            ))
          )}
        </View>

        <View style={styles.section}>
          <Text style={styles.sectionTitle}>Help</Text>
          <Row label="How Ometto works" onPress={() => router.push('/intro')} />
        </View>

        <View style={styles.section}>
          <Text style={styles.sectionTitle}>Your data</Text>
          <Row label={dataExport.label} disabled={dataExport.isBusy} onPress={dataExport.press} />
          <Row label="Blocked hikers" onPress={() => router.push('/blocked')} />
          <Row label="Delete account" isDanger onPress={() => setIsDeleting(true)} />
        </View>

        <View style={styles.section}>
          <Text style={styles.sectionTitle}>Legal</Text>
          <Row label="Privacy Policy" onPress={() => router.push('/privacy')} />
          <Row label="Terms of Use" onPress={() => router.push('/terms')} />
          <Row label="Credits" onPress={() => router.push('/credits')} />
          <Row label="Contact us" onPress={() => Linking.openURL(`mailto:${CONTACT_EMAIL}`)} />
        </View>

        <View style={styles.signOutRow}>
          <TouchableOpacity
            style={styles.signOutButton}
            onPress={() => setIsChoosingSignOut((open) => !open)}
            accessibilityRole="button"
            accessibilityLabel="Sign Out"
            accessibilityState={{ expanded: isChoosingSignOut }}
          >
            <Text style={styles.signOutText}>Sign Out</Text>
          </TouchableOpacity>
          {isChoosingSignOut && (
            <View style={styles.signOutChoices}>
              <TouchableOpacity style={styles.signOutChoice} onPress={signOutHere} accessibilityRole="button">
                <Text style={styles.itemLabel}>Only here</Text>
              </TouchableOpacity>
              <TouchableOpacity style={[styles.signOutChoice, styles.signOutSecond]} onPress={signOutEverywhere} accessibilityRole="button">
                <Text style={styles.itemLabel}>Everywhere</Text>
              </TouchableOpacity>
            </View>
          )}
        </View>
        <MapCredit />
        {user?.stravaLinked && <PoweredByStrava />}
        </View>
      </PageScroll>
      {isDeleting && <DeleteAccountSheet onClose={() => setIsDeleting(false)} onDelete={deleteAccount} />}
    </Screen>
  );
}

function Row({ label, onPress, disabled, isDanger }: { label: string; onPress: () => void; disabled?: boolean; isDanger?: boolean }) {
  return (
    <TouchableOpacity style={styles.row} onPress={onPress} disabled={disabled} accessibilityRole="button" accessibilityLabel={label}>
      <Text style={[styles.itemLabel, isDanger && styles.danger]}>{label}</Text>
      <Ionicons name="chevron-forward" size={20} color={Colors.textSecondary} aria-hidden />
    </TouchableOpacity>
  );
}

const styles = StyleSheet.create({
  content: {
    paddingHorizontal: Spacing.screen,
  },
  section: {
    marginBottom: Spacing.section,
  },
  sectionTitle: {
    fontSize: 13,
    fontWeight: '600',
    color: Colors.textSecondary,
    textTransform: 'uppercase',
    letterSpacing: 1,
    marginBottom: 12,
  },
  item: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    gap: 16,
    paddingVertical: 12,
    borderBottomWidth: 1,
    borderBottomColor: Colors.border,
  },
  itemLabel: {
    fontSize: 16,
    color: Colors.text,
  },
  itemValue: {
    flexShrink: 1,
    textAlign: 'right',
    fontSize: 16,
    color: Colors.textSecondary,
  },
  itemSub: {
    fontSize: 12,
    color: Colors.textSecondary,
    marginTop: 2,
  },
  row: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    minHeight: 52,
    borderBottomWidth: 1,
    borderBottomColor: Colors.border,
  },
  danger: {
    color: Colors.error,
  },
  syncCard: {
    backgroundColor: Colors.surface,
    borderRadius: Radius.card,
    padding: Spacing.card,
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    borderWidth: 1,
    borderColor: Colors.border,
  },
  reconnect: {
    minHeight: 44,
    justifyContent: 'center',
    alignSelf: 'flex-start',
  },
  reconnectText: {
    color: Colors.primary,
    fontSize: 14,
    fontWeight: '600',
  },
  syncLeft: {
    flex: 1,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 15,
  },
  stravaIcon: {
    width: 40,
    height: 40,
    borderRadius: 20,
    backgroundColor: '#FC6100',
    justifyContent: 'center',
    alignItems: 'center',
  },
  syncTitle: {
    fontSize: 16,
    fontWeight: '600',
    color: Colors.text,
  },
  syncSub: {
    fontSize: 12,
    color: Colors.textSecondary,
    marginTop: 2,
  },
  ignoredItem: {
    flexDirection: 'row',
    gap: 16,
    alignItems: 'center',
    paddingVertical: 12,
    borderBottomWidth: 1,
    borderBottomColor: Colors.border,
  },
  ignoredName: {
    fontSize: 16,
    color: Colors.text,
    fontWeight: '500',
  },
  ignoredDate: {
    fontSize: 12,
    color: Colors.textSecondary,
    marginTop: 2,
  },
  restoreBtn: {
    backgroundColor: Colors.surfaceSecondary,
    minHeight: 44,
    minWidth: 44,
    justifyContent: 'center',
    paddingHorizontal: 12,
    borderRadius: Radius.control,
    borderWidth: 1,
    borderColor: Colors.primary,
  },
  restoreBtnText: { ...BUTTON_TEXT, color: Colors.primary },
  emptyText: {
    fontSize: 14,
    color: Colors.textSecondary,
    fontStyle: 'italic',
    textAlign: 'center',
    paddingVertical: 10,
  },
  signOutRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    marginBottom: 12,
  },
  signOutChoices: {
    flex: 1,
    borderRadius: Radius.control,
    borderWidth: 1,
    borderColor: Colors.border,
    backgroundColor: Colors.surface,
  },
  signOutChoice: {
    minHeight: 48,
    justifyContent: 'center',
    alignItems: 'center',
  },
  signOutSecond: {
    borderTopWidth: 1,
    borderTopColor: Colors.border,
  },
  signOutButton: {
    flex: 1,
    minHeight: 48,
    justifyContent: 'center',
    borderRadius: Radius.control,
    borderWidth: 1,
    borderColor: Colors.error,
    alignItems: 'center',
  },
  signOutText: {
    color: Colors.error,
    fontSize: 16,
    fontWeight: '600',
  },
});
