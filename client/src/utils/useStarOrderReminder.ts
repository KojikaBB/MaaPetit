import { useEffect } from 'react';
import { invoke } from '@tauri-apps/api/core';
import { listen } from '@tauri-apps/api/event';
import i18n from '@/i18n';
import { useExplorationStore } from '@/services/explorationService';
import { useAppStore } from '@/stores/appStore';
import { canRemindStarOrder } from '@/types/exploration';
import { getConfiguredExternalNotificationConfigs } from './notificationConfig';
import { dispatchExternalNotification } from './sendExternalNotification';
import { automaticWeixin } from './weixinSession';
import { loggers } from './logger';

// The F9 preference stays enabled while a task temporarily owns the game window.
export function useStarOrderReminder() {
  const master = useExplorationStore(s => s.enabled);
  const selected = useAppStore(s => s.explorationSettings.AssistStarOrder);
  const muted = useAppStore(s => !!s.explorationSettings.starOrderMuted);
  const enabled = master && !!selected;

  useEffect(() => {
    if (!canRemindStarOrder) return;
    const unlisten = listen<number>('star-order-hour', async ({ payload: hour }) => {
      // Match the native timer's first-minute window after a WebView stall or resume.
      const ageMs = Date.now() - hour * 3_600_000;
      if (!Number.isInteger(hour) || ageMs < 0 || ageMs >= 60_000) return;
      const state = useAppStore.getState();
      if (!useExplorationStore.getState().enabled || !state.explorationSettings.AssistStarOrder) return;
      if (!state.externalNotification.delivery.enable) return;
      const channels = getConfiguredExternalNotificationConfigs(state.externalNotification);
      const weixinId = automaticWeixin()?.id;
      if (!channels.length && !weixinId) return;
      await dispatchExternalNotification(
        channels,
        i18n.t('residentAssist.features.AssistStarOrder.title'),
        i18n.t('residentAssist.features.AssistStarOrder.message'),
        'run',
        { starOrder: true, weixinId },
      );
    });
    return () => { void unlisten.then(detach => detach()); };
  }, []);

  useEffect(() => {
    if (!canRemindStarOrder) return;
    void invoke('sync_star_order_reminder', { enabled, muted })
      .catch(error => loggers.app.warn('Star order timer', error));
  }, [enabled, muted]);
}
