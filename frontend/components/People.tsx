import React from 'react';
import { Avatar } from './Avatar';
import { ActivityIndicator, StyleSheet, Text, TextInput, TextInputProps, TouchableOpacity, View } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { router } from 'expo-router';
import { Colors } from '../constants/Colors';
import { goBack } from '../lib/navigation';
import { BUTTON_TEXT, Radius, Spacing } from '../constants/Layout';
import { useFocusBorder } from '../hooks/useFocusBorder';
import { HEADING_SCALE } from '../constants/Layout';

/** Shared building blocks for the followers, following, requests and find-hikers screens. */

/**
 * `compact` is one row, for screens that need the room, and with `isTab` for a page of the
 * bar at the bottom, which has nothing to go back to.
 */
export function PeopleHeader({ word, definition, compact, isTab }: { word: string; definition?: string; compact?: boolean; isTab?: boolean }) {
  if (compact) {
    return (
      <View style={styles.headerRow}>
        {!isTab && (
          <TouchableOpacity onPress={goBack} style={styles.backButtonInRow} accessibilityRole="button" accessibilityLabel="Go back">
            <Ionicons name="arrow-back" size={24} color={Colors.text} />
          </TouchableOpacity>
        )}
        <Text style={styles.headerWordInRow} accessibilityRole="header" maxFontSizeMultiplier={HEADING_SCALE}>{word}</Text>
      </View>
    );
  }
  return (
    <View style={styles.header}>
      <TouchableOpacity onPress={goBack} style={styles.backButton} accessibilityRole="button" accessibilityLabel="Go back">
        <Ionicons name="arrow-back" size={24} color={Colors.text} />
      </TouchableOpacity>
      <Text style={styles.headerWord} accessibilityRole="header" maxFontSizeMultiplier={HEADING_SCALE}>{word}</Text>
      <Text style={styles.headerPart}>noun • <Text style={styles.headerDefinition}>{definition}</Text></Text>
    </View>
  );
}

/** `compact` leaves less room under it. */
export function SearchField({ isSearching, compact, onFocus, onBlur, ...inputProps }: TextInputProps & { ref?: React.Ref<TextInput>; isSearching?: boolean; compact?: boolean }) {
  const { focusStyle, focusProps } = useFocusBorder(inputProps.autoFocus);
  return (
    <View style={[styles.search, compact && { marginBottom: 12 }, focusStyle]}>
      <Ionicons name="search-outline" size={20} color={Colors.textSecondary} />
      <TextInput
        style={[styles.searchInput, { outlineStyle: 'none' } as any]}
        placeholderTextColor={Colors.textSecondary}
        accessibilityLabel={inputProps.placeholder}
        autoCapitalize="none"
        autoCorrect={false}
        selectionColor={Colors.primary}
        onFocus={(event) => {
          focusProps.onFocus();
          onFocus?.(event);
        }}
        onBlur={(event) => {
          focusProps.onBlur();
          onBlur?.(event);
        }}
        {...inputProps}
      />
      {isSearching && <ActivityIndicator size="small" color={Colors.primary} />}
      {inputProps.value ? (
        <TouchableOpacity
          style={styles.clear}
          onPress={() => inputProps.onChangeText?.('')}
          accessibilityRole="button"
          accessibilityLabel="Clear search"
        >
          <Ionicons name="close-circle" size={20} color={Colors.textSecondary} />
        </TouchableOpacity>
      ) : null}
    </View>
  );
}

interface PersonRowProps {
  /** Opens their page from their picture and name. */
  userId?: string;
  /** The address of their profile picture. */
  picture?: string | null;
  name?: string | null;
  username?: string | null;
  /** Action buttons, kept at full size while long names truncate. */
  children?: React.ReactNode;
}

export function PersonRow({ userId, name, username, picture, children }: PersonRowProps) {
  const displayName = name || username || 'Hiker';
  return (
    <View style={styles.row}>
      <TouchableOpacity
        style={styles.who}
        onPress={() => router.push(`/user/${userId}`)}
        disabled={!userId}
        accessibilityRole={userId ? 'link' : undefined}
        accessibilityLabel={[displayName, username && `@${username}`].filter(Boolean).join(', ')}
      >
        <Avatar name={displayName} picture={picture} style={styles.avatar} textStyle={styles.avatarText} />
        <View style={styles.names}>
          <Text style={styles.name} numberOfLines={2}>{displayName}</Text>
          {username ? <Text style={styles.handle} numberOfLines={1}>@{username}</Text> : null}
        </View>
      </TouchableOpacity>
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
            variant === 'primary' && { color: Colors.onPrimary },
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
  scrollContent: { paddingHorizontal: Spacing.screen, paddingBottom: 60 },
  card: { backgroundColor: Colors.surface, borderWidth: 1, borderColor: Colors.border, borderRadius: Radius.card, overflow: 'hidden' },
  emptyText: { color: Colors.textSecondary, fontSize: 14, fontStyle: 'italic', marginTop: 8 },
});

const styles = StyleSheet.create({
  header: { paddingHorizontal: Spacing.screen, paddingTop: 12, paddingBottom: 20 },
  backButton: { width: 44, height: 44, justifyContent: 'center', marginBottom: 8 },
  headerRow: { flexDirection: 'row', alignItems: 'center', minHeight: 56, paddingHorizontal: Spacing.screen, paddingTop: 4, paddingBottom: 8 },
  backButtonInRow: { width: 44, height: 44, justifyContent: 'center' },
  headerWordInRow: { flex: 1, fontSize: 24, color: Colors.text, letterSpacing: -0.5, fontWeight: '300' },
  headerWord: { fontSize: 48, color: Colors.text, letterSpacing: -1, fontWeight: '300' },
  headerPart: { fontSize: 14, color: Colors.primary, fontStyle: 'italic', marginTop: 4 },
  headerDefinition: { fontWeight: '600', color: Colors.textSecondary, fontStyle: 'normal' },
  search: { flexDirection: 'row', alignItems: 'center', backgroundColor: Colors.surfaceSecondary, paddingHorizontal: 16, height: 48, borderWidth: 1, borderColor: Colors.border, borderRadius: Radius.control, gap: 12, marginHorizontal: Spacing.screen, marginBottom: 24 },
  // Reaches the field's edge, so the icon lines up with its padding
  clear: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center', marginRight: -12 },
  // 16px keeps iOS Safari from zooming the page when the field is focused.
  searchInput: { flex: 1, minWidth: 0, color: Colors.text, fontSize: 16, fontWeight: '300' },
  row: { flexDirection: 'row', alignItems: 'center', padding: Spacing.card, gap: 12, marginTop: -1, borderTopWidth: 1, borderTopColor: Colors.border },
  avatar: { width: 42, height: 42, borderRadius: Radius.control, backgroundColor: Colors.surfaceSecondary, alignItems: 'center', justifyContent: 'center', borderWidth: 1, borderColor: Colors.border },
  avatarText: { color: Colors.text, fontWeight: '700', fontSize: 18 },
  who: { flex: 1, minWidth: 0, flexDirection: 'row', alignItems: 'center', gap: 12 },
  names: { flex: 1, minWidth: 0 },
  name: { fontSize: 16, color: Colors.text, fontWeight: '400' },
  handle: { fontSize: 12, color: Colors.textSecondary, marginTop: 2 },
  actions: { flexDirection: 'row', alignItems: 'center', gap: 8, flexShrink: 0 },
  button: { minHeight: 44, minWidth: 44, alignItems: 'center', justifyContent: 'center', borderRadius: Radius.control, paddingHorizontal: 12, backgroundColor: Colors.surfaceSecondary, borderWidth: 1, borderColor: Colors.border },
  buttonPrimary: { backgroundColor: Colors.primary, borderColor: Colors.primary },
  buttonText: { ...BUTTON_TEXT, color: Colors.textSecondary },
});
