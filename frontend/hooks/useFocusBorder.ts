import { useState } from 'react';
import { Colors } from '../constants/Colors';

/** Turns a field's border green while it has focus, since the browser's own outline is switched off. */
export function useFocusBorder(startsFocused = false) {
  // A field that takes the focus by itself does so before it can report it
  const [isFocused, setIsFocused] = useState(startsFocused);
  return {
    focusStyle: isFocused ? { borderColor: Colors.primary } : null,
    focusProps: { onFocus: () => setIsFocused(true), onBlur: () => setIsFocused(false) },
  };
}
