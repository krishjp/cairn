import React, { useEffect, useState } from 'react';
import { StyleProp, Text, TextStyle, View, ViewStyle } from 'react-native';
import { AVATAR_SCALE } from '../constants/Layout';
import { mediaUrl } from '../lib/media';
import { KeptImage } from './KeptImage';

interface Props {
  name: string;
  /** The address of their picture, if they have one. */
  picture?: string | null;
  /** The frame, and the letter shown without a picture. */
  style: StyleProp<ViewStyle>;
  textStyle: StyleProp<TextStyle>;
}

/** A person's picture in a rounded square, or their initial. */
export function Avatar({ name, picture, style, textStyle }: Props) {
  const [hasFailed, setHasFailed] = useState(false);
  useEffect(() => setHasFailed(false), [picture]);
  return (
    <View style={[style, { overflow: 'hidden' }]}>
      {picture && !hasFailed ? (
        <KeptImage uri={mediaUrl(picture)} style={{ width: '100%', height: '100%' }} onError={() => setHasFailed(true)} accessibilityIgnoresInvertColors />
      ) : (
        <Text style={textStyle} maxFontSizeMultiplier={AVATAR_SCALE}>{(name[0] || 'U').toUpperCase()}</Text>
      )}
    </View>
  );
}
