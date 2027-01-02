import { Platform } from 'react-native';

/** Corner sizes. Circles, such as map dots, use half their width instead. */
export const Radius = {
  control: 8, // Buttons, inputs, badges, avatars
  card: 12,
  sheet: 20,
};

export const Spacing = {
  screen: 24, // Side margin of every screen
  card: 16, // Inside a card
  gap: 12, // Between cards
  section: 32, // Between sections
};

/** The words on every small button. The large ones across a page are a size up. */
export const BUTTON_TEXT = { fontSize: 14, fontWeight: '600' } as const;

/**
 * The buttons that sign you in. Apple wants its own no smaller than the others, with text 43% of its height.
 * https://developer.apple.com/design/human-interface-guidelines/sign-in-with-apple
 */
export const SIGN_IN_BUTTON = { height: 44, fontSize: 19 } as const;

/** How far big headings and avatar letters follow the phone's text size. Body text follows it all the way. */
export const HEADING_SCALE = 1.3;
export const AVATAR_SCALE = 1.2;

/**
 * Dragging a page closes the phone's keyboard. Not on the web, where any scroll counts, also the one that
 * brings a field into view, so the field would lose its focus.
 */
export const DISMISS_KEYBOARD = Platform.OS === 'web' ? 'none' : 'on-drag';
