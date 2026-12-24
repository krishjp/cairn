import React from 'react';
import { ActivityIndicator, StyleSheet, Text, TextInput, TextInputProps, TouchableOpacity, View } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { Colors } from '../constants/Colors';
import { goBack } from '../lib/navigation';

/** Shared building blocks for the followers, following, requests and find-hikers screens. */

export function PeopleHeader({ word, definition }: { word: string; definition: string }) {
  return (
    <View style={styles.header}>
      <TouchableOpacity onPress={goBack} style={styles.backButton} accessibilityRole="button" accessibilityLabel="Go back">
        <Ionicons name="arrow-back" size={24} color={Colors.text} />
      </TouchableOpacity>
      <Text style={styles.headerWord} accessibilityRole="header">{word}</Text>
      <Text style={styles.headerPart}>noun • <Text style={styles.headerDefinition}>{definition}</Text></Text>
    </View>
  );
}

export function SearchField({ isSearching, ...inputProps }: TextInputProps & { isSearching?: boolean }) {
  return (
    <View style={styles.search}>
      <Ionicons name="search-outline" size={20} color={Colors.textSecondary} />
      <TextInput
        style={[styles.searchInput, { outlineStyle: 'none' } as any]}
        placeholderTextColor={Colors.textSecondary}
        accessibilityLabel={inputProps.placeholder}
        autoCapitalize="none"
        autoCorrect={false}
        selectionColor={Colors.primary}
        {...inputProps}
      />
      {isSearching && <ActivityIndicator size="small" color={Colors.primary} />}
    </View>
  );
}

interface PersonRowProps {
  name?: string | null;
  username?: string | null;
  /** Action buttons, kept at full size while long names truncate. */
  children?: React.ReactNode;
}

export function PersonRow({ name, username, children }: PersonRowProps) {
  const displayName = name || username || 'Hiker';
  return (
    <View style={styles.row}>
      <View style={styles.avatar}>
        <Text style={styles.avatarText}>{displayName[0].toUpperCase()}</Text>
      </View>
      <View style={styles.names}>
        <Text style={styles.name} numberOfLines={2}>{displayName}</Text>
        {username ? <Text style={styles.handle} numberOfLines={1}>@{username}</Text> : null}
      </View>
      <View style={styles.actions}>{children}</View>
    </View>
  );
}

interface SmallButtonProps {
  label: string;
  onPress: () => void;
  variant?: 'primary' | 'quiet' | 'danger';
  /** Shown instead of the label, which stays as the accessible name. */
  icon?: React.ComponentProps<typeof Ionicons>['name'];
}

export function SmallButton({ label, onPress, variant = 'quiet', icon }: SmallButtonProps) {
  return (
    <TouchableOpacity
      onPress={onPress}
      style={[styles.button, variant === 'primary' && styles.buttonPrimary]}
      accessibilityRole="button"
      accessibilityLabel={label}
    >
      {icon ? (
        <Ionicons name={icon} size={18} color={Colors.textSecondary} />
      ) : (
        <Text
          style={[
            styles.buttonText,
            variant === 'primary' && { color: 'white' },
            variant === 'danger' && { color: Colors.error },
          ]}
        >
          {label}
        </Text>
      )}
    </TouchableOpacity>
  );
}

export function matchesPerson(person: { display_name?: string | null; username?: string | null }, query: string) {
  const q = query.trim().toLowerCase();
  return [person.display_name, person.username].some((value) => (value ?? '').toLowerCase().includes(q));
}

export const peopleStyles = StyleSheet.create({
  scrollContent: { paddingHorizontal: 24, paddingBottom: 60 },
  card: { backgroundColor: Colors.surface, borderWidth: 1, borderBottomWidth: 0, borderColor: Colors.border },
  emptyText: { color: Colors.textSecondary, fontSize: 14, fontStyle: 'italic', marginTop: 8 },
});

const styles = StyleSheet.create({
  header: { paddingHorizontal: 24, paddingTop: 12, paddingBottom: 20 },
  backButton: { width: 44, height: 44, justifyContent: 'center', marginBottom: 8 },
  headerWord: { fontSize: 48, color: Colors.text, letterSpacing: -1, fontWeight: '300' },
  headerPart: { fontSize: 14, color: Colors.primary, fontStyle: 'italic', marginTop: 4 },
  headerDefinition: { fontWeight: '600', color: Colors.textSecondary, fontStyle: 'normal' },
  search: { flexDirection: 'row', alignItems: 'center', backgroundColor: Colors.surfaceSecondary, paddingHorizontal: 16, height: 48, borderWidth: 1, borderColor: Colors.border, gap: 12, marginHorizontal: 24, marginBottom: 24 },
  // 16px keeps iOS Safari from zooming the page when the field is focused.
  searchInput: { flex: 1, minWidth: 0, color: Colors.text, fontSize: 16, fontWeight: '300' },
  row: { flexDirection: 'row', alignItems: 'center', padding: 16, gap: 12, borderBottomWidth: 1, borderBottomColor: Colors.border },
  avatar: { width: 42, height: 42, borderRadius: 4, backgroundColor: Colors.surfaceSecondary, alignItems: 'center', justifyContent: 'center', borderWidth: 1, borderColor: Colors.border },
  avatarText: { color: Colors.text, fontWeight: '700', fontSize: 18 },
  names: { flex: 1, minWidth: 0 },
  name: { fontSize: 16, color: Colors.text, fontWeight: '400' },
  handle: { fontSize: 12, color: Colors.textSecondary, marginTop: 2 },
  actions: { flexDirection: 'row', alignItems: 'center', gap: 8, flexShrink: 0 },
  button: { minHeight: 40, justifyContent: 'center', paddingHorizontal: 12, backgroundColor: Colors.surfaceSecondary, borderWidth: 1, borderColor: Colors.border },
  buttonPrimary: { backgroundColor: Colors.primary, borderColor: Colors.primary },
  buttonText: { color: Colors.textSecondary, fontSize: 11, fontWeight: '700', textTransform: 'uppercase' },
});
