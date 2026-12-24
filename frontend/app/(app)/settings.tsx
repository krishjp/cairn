import React, { useEffect, useState } from 'react';
import { StyleSheet, Text, View, TouchableOpacity, ScrollView, ActivityIndicator } from 'react-native';
import { toSessionUser, useAuth } from '../../context/AuthContext';
import { Colors } from '../../constants/Colors';
import { Ionicons } from '@expo/vector-icons';
import { router } from 'expo-router';
import { MapCredit } from '../../components/MapCredit';
import { PoweredByStrava } from '../../components/PoweredByStrava';
import { Screen } from '../../components/Screen';
import { confirm, notify } from '../../lib/dialogs';
import { goBack } from '../../lib/navigation';

export default function Settings() {
  const { user, token, api, signOut, signIn } = useAuth();
  const [isSyncing, setIsSyncing] = useState(false);
  const [ignoredActivities, setIgnoredActivities] = useState<any[]>([]);
  const [isLoadingIgnored, setIsLoadingIgnored] = useState(true);
  const [isPrivate, setIsPrivate] = useState(user?.isPrivate ?? false);

  useEffect(() => {
    fetchIgnored();
  }, []);

  const handleSync = async () => {
    setIsSyncing(true);
    try {
      const data = await api('/strava/sync', { method: 'POST' });
      // Hikes along part of a trail wait for the user to confirm which part
      const { unmatched_activities } = await api('/ranking/personal-leaderboard', { query: { limit: 1 } });
      const partCount = unmatched_activities.filter((activity: any) => activity.suggestion).length;
      const summary = `Successfully synced ${data.synced} new activities.`;
      if (partCount > 0) {
        const hikes = partCount === 1 ? '1 hike looks' : `${partCount} hikes look`;
        notify('Sync Complete', `${summary} ${hikes} like part of a longer trail. Check them in My Rankings.`);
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
    try {
      setIgnoredActivities(await api('/strava/ignored'));
    } catch (e) {
      console.error('Failed to load hidden activities:', e);
    } finally {
      setIsLoadingIgnored(false);
    }
  };

  const handleRestore = async (activityId: string) => {
    try {
      await api('/strava/restore', { method: 'POST', query: { activity_id: activityId } });
      setIgnoredActivities((prev) => prev.filter((act) => act.id !== activityId));
      notify('Restored', 'Activity has been moved back to your staging area.');
    } catch (e: any) {
      notify('Restore Failed', e.message);
    }
  };

  const handleTogglePrivacy = async (newValue: boolean) => {
    setIsPrivate(newValue);
    try {
      const profile = await api('/users/me', { method: 'PATCH', body: { is_private: newValue } });
      signIn(toSessionUser(profile, token!));
    } catch (error) {
      setIsPrivate(!newValue);
      notify('Error', 'Failed to update privacy settings.');
    }
  };

  const handleSignOut = async () => {
    if (await confirm('Sign Out', 'Are you sure you want to sign out?', 'Sign Out')) {
      signOut();
      router.replace('/');
    }
  };

  return (
    <Screen>
      <View style={styles.header}>
        <TouchableOpacity onPress={goBack} style={styles.backButton} accessibilityRole="button" accessibilityLabel="Go back">
          <Ionicons name="arrow-back" size={24} color={Colors.text} />
        </TouchableOpacity>
        <Text style={styles.title}>Settings</Text>
        <View style={styles.backButton} />
      </View>

      <ScrollView contentContainerStyle={styles.content}>
        <View style={styles.section}>
          <Text style={styles.sectionTitle}>Account</Text>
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
          <View style={styles.item}>
            <View style={{ flex: 1 }}>
              <Text style={styles.itemLabel}>Private Account</Text>
              <Text style={styles.itemSub}>Only approved followers can see your trails.</Text>
            </View>
            <TouchableOpacity
              onPress={() => handleTogglePrivacy(!isPrivate)}
              style={[styles.toggle, isPrivate && styles.toggleActive]}
              hitSlop={12}
              accessibilityRole="switch"
              accessibilityLabel="Private account"
              aria-checked={isPrivate}
            >
              <View style={[styles.toggleKnob, isPrivate && styles.toggleKnobActive]} />
            </TouchableOpacity>
          </View>
        </View>

        <View style={styles.section}>
          <Text style={styles.sectionTitle}>Integrations</Text>
          <TouchableOpacity 
            style={styles.syncCard} 
            onPress={user?.stravaLinked ? handleSync : connectStrava}
            disabled={isSyncing}
            accessibilityRole="button"
          >
            <View style={styles.syncLeft}>
              <View style={styles.stravaIcon}>
                <Ionicons name="flash" size={20} color="white" />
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

        <View style={styles.section}>
          <Text style={styles.sectionTitle}>Hidden Activities</Text>
          {isLoadingIgnored ? (
            <ActivityIndicator color={Colors.primary} size="small" />
          ) : ignoredActivities.length === 0 ? (
            <Text style={styles.emptyText}>No hidden activities</Text>
          ) : (
            ignoredActivities.map(act => (
              <View key={act.id} style={styles.ignoredItem}>
                <View style={{ flex: 1 }}>
                  <Text style={styles.ignoredName}>{act.name}</Text>
                  <Text style={styles.ignoredDate}>{act.start_date ? new Date(act.start_date).toLocaleDateString() : 'No date'}</Text>
                </View>
                <TouchableOpacity onPress={() => handleRestore(act.id)} style={styles.restoreBtn}>
                  <Text style={styles.restoreBtnText}>Restore</Text>
                </TouchableOpacity>
              </View>
            ))
          )}
        </View>

        <TouchableOpacity style={styles.signOutButton} onPress={handleSignOut}>
          <Text style={styles.signOutText}>Sign Out</Text>
        </TouchableOpacity>
        <MapCredit />
        {user?.stravaLinked && <PoweredByStrava />}
      </ScrollView>
    </Screen>
  );
}

const styles = StyleSheet.create({
  header: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    paddingHorizontal: 20,
    paddingVertical: 8,
    borderBottomWidth: 1,
    borderBottomColor: Colors.border,
  },
  backButton: {
    width: 44,
    height: 44,
    justifyContent: 'center',
  },
  title: {
    fontSize: 18,
    fontWeight: '700',
    color: Colors.text,
  },
  content: {
    padding: 20,
  },
  section: {
    marginBottom: 30,
  },
  sectionTitle: {
    fontSize: 13,
    fontWeight: '600',
    color: Colors.textSecondary,
    textTransform: 'uppercase',
    letterSpacing: 1,
    marginBottom: 15,
    marginLeft: 5,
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
  toggle: {
    width: 50,
    height: 24,
    backgroundColor: Colors.surfaceSecondary,
    borderWidth: 1,
    borderColor: Colors.border,
    padding: 2,
    justifyContent: 'center',
  },
  toggleActive: {
    backgroundColor: Colors.primary,
    borderColor: Colors.primary,
  },
  toggleKnob: {
    width: 18,
    height: 18,
    backgroundColor: Colors.textSecondary,
  },
  toggleKnobActive: {
    backgroundColor: 'white',
    marginLeft: 26, // Manual shift instead of transform for stability in some RN environments
  },
  syncCard: {
    backgroundColor: Colors.surface,
    borderRadius: 16,
    padding: 16,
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
    paddingHorizontal: 5,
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
    paddingHorizontal: 12,
    paddingVertical: 6,
    borderWidth: 1,
    borderColor: Colors.primary,
  },
  restoreBtnText: {
    fontSize: 12,
    color: Colors.primary,
    fontWeight: '600',
  },
  emptyText: {
    fontSize: 14,
    color: Colors.textSecondary,
    fontStyle: 'italic',
    textAlign: 'center',
    paddingVertical: 10,
  },
  signOutButton: {
    marginTop: 20,
    paddingVertical: 15,
    borderRadius: 12,
    borderWidth: 1,
    borderColor: '#FF5252',
    alignItems: 'center',
  },
  signOutText: {
    color: '#FF5252',
    fontSize: 16,
    fontWeight: '600',
  },
});
