import React, { useEffect, useState } from 'react';
import { Image, type ImageProps } from 'react-native';
import { keepPhoto, keptPhoto } from '../lib/photoCache';

/** An image from an address, shown from the phone's own copy where one is kept: see photoCache.ts. */
export function KeptImage({ uri, ...props }: Omit<ImageProps, 'source'> & { uri: string }) {
  const [found, setFound] = useState<{ uri: string; from: string } | null>(null);
  // Read while drawing, so that a kept photo is there from the first frame
  const kept = keptPhoto(uri);
  useEffect(() => {
    if (kept !== null) return;
    let isCurrent = true;
    keepPhoto(uri).then((at) => isCurrent && setFound({ uri: at, from: uri }));
    return () => {
      isCurrent = false;
    };
  }, [uri, kept]);
  const source = kept ?? (found?.from === uri ? found.uri : null);
  return <Image {...props} source={source ? { uri: source } : undefined} />;
}
