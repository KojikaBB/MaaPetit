import { useEffect } from 'react';
import { invoke } from '@tauri-apps/api/core';
import { listen } from '@tauri-apps/api/event';
import i18n from '@/i18n';
import { useExplorationStore } from '@/services/explorationService';
import { useAppStore } from '@/stores/appStore';
import { canRemindStarOrder } from '@/types/exploration';
import { beginSubscriptionNotification } from '@/components/app/subscriptionNotifications/subscriptionNotification';
import { loggers } from './logger';

function canSend(hour: number) {
  const ageMs = Date.now() - hour * 3_600_000;
  const state = useAppStore.getState();
  return Number.isInteger(hour) && ageMs >= 0 && ageMs < 60_000 &&
    useExplorationStore.getState().enabled && state.explorationSettings.AssistStarOrder &&
    state.externalNotification.delivery.enable;
}

// The F9 preference stays enabled while a task temporarily owns the game window.
export function useStarOrderReminder() {
  const master = useExplorationStore(s => s.enabled);
  const selected = useAppStore(s => s.explorationSettings.AssistStarOrder);
  const muted = useAppStore(s => !!s.explorationSettings.starOrderMuted);
  const enabled = master && !!selected;

  useEffect(() => {
    if (!canRemindStarOrder) return;
    const unlisten = listen<number>('star-order-hour', async ({ payload: hour }) => {
      if (!canSend(hour)) return;
      try {
        const plan = await beginSubscriptionNotification('starOrder');
        if (!plan) return;
        try {
          // F9 may have changed or the first minute elapsed during the host call.
          if (!canSend(hour)) return;
          await plan.submit(
            i18n.t('residentAssist.features.AssistStarOrder.title'),
            i18n.t('residentAssist.features.AssistStarOrder.message'),
          );
        } finally {
          await plan.cancel();
        }
      } catch {
        loggers.app.warn('Star order notification request failed');
      }
    });
    return () => { void unlisten.then(detach => detach()); };
  }, []);

  useEffect(() => {
    if (!canRemindStarOrder) return;
    void invoke('sync_star_order_reminder', { enabled, muted })
      .catch(error => loggers.app.warn('Star order timer', error));
  }, [enabled, muted]);
}
