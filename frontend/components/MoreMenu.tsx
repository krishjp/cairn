import React, { useEffect, useRef, useState } from 'react';
import { StyleSheet, TouchableOpacity } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { Colors } from '../constants/Colors';
import { Sheet, SheetButton } from './Sheet';
import { TrailAction } from './TrailActions';

export interface MenuItem {
  label: string;
  onPress?: () => void;
  /** A second step shown in the same sheet, instead of doing something at once */
  page?: React.ReactNode;
  isDestructive?: boolean;
}

/** Longer than a sheet takes to fade: iOS can't open one dialog while another is closing. */
const CLOSED_AFTER_MS = 450;

/** The three dots, and the less used actions behind them. */
export function MoreMenu({ title, items, isInBar }: { title: string; items: MenuItem[]; isInBar?: boolean }) {
  const [isOpen, setIsOpen] = useState(false);
  const [step, setStep] = useState<string | null>(null);
  const waiting = useRef<ReturnType<typeof setTimeout>>(undefined);
  useEffect(() => () => clearTimeout(waiting.current), []);

  const close = () => {
    setIsOpen(false);
    setStep(null);
  };
  const choose = (item: MenuItem) => {
    if (item.page) return setStep(item.label);
    close();
    waiting.current = setTimeout(() => item.onPress?.(), CLOSED_AFTER_MS);
  };
  const open = () => setIsOpen(true);
  const page = items.find((item) => item.label === step)?.page;

  return (
    <>
      {isInBar ? (
        <TrailAction icon="ellipsis-horizontal" label="More" caption="More" onPress={open} />
      ) : (
        <TouchableOpacity style={styles.dots} onPress={open} accessibilityRole="button" accessibilityLabel={`More for ${title}`}>
          <Ionicons name="ellipsis-horizontal" size={22} color={Colors.textSecondary} />
        </TouchableOpacity>
      )}
      <Sheet visible={isOpen} title={step?.toLowerCase() ?? title} onClose={close} onBack={step ? () => setStep(null) : undefined}>
        {page ?? items.map((item) => <SheetButton key={item.label} label={item.label} quiet isDestructive={item.isDestructive} onPress={() => choose(item)} />)}
      </Sheet>
    </>
  );
}

const styles = StyleSheet.create({
  dots: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center' },
});
