import React, { useState } from 'react';
import { View, Text, TextInput, TouchableOpacity, FlatList, StyleSheet } from 'react-native';
import { useLocalSearchParams, useRouter } from 'expo-router';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { apiClient, getCurrentAccount } from '../../../../api/client';
import { enqueueClaimSubmission, markOutboxItemCompleted } from '../../../../outbox/db';
import { outboxDispatcher } from '../../../../outbox/dispatcher';
import { SessionMessage, Envelope } from '../../../../api/generated/client';

export default function ChatScreen() {
  const { id: sessionId } = useLocalSearchParams<{ id: string }>();
  const router = useRouter();
  const queryClient = useQueryClient();
  const [inputText, setInputText] = useState('');
  const [isAttested, setIsAttested] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);

  const { data: session } = useQuery({
    queryKey: ['session', sessionId],
    queryFn: () => apiClient.getSession(sessionId!),
    enabled: !!sessionId,
    refetchInterval: 2000,
  });

  const postMessageMutation = useMutation({
    mutationFn: async (text: string) => {
      const clientTurnId = `turn_${Date.now()}`;
      const idemKey = `idem_msg_${Date.now()}_${Math.random().toString(36).substring(2, 9)}`;
      return apiClient.postMessage(
        sessionId!,
        {
          clientTurnId,
          inReplyTo: session?.messages[session.messages.length - 1]?.messageId || 'root',
          text,
        },
        idemKey
      );
    },
    onSuccess: (updated) => {
      queryClient.setQueryData(['session', sessionId], updated);
      setInputText('');
    },
  });

  const handleSend = () => {
    if (!inputText.trim()) return;
    postMessageMutation.mutate(inputText.trim());
  };

  const handleOfflineOrOnlineSubmit = async (summaryEnvelope: any) => {
    if (!isAttested) return;
    if (!session?.requiredEvidenceIds?.length) return; // required evidence must be accepted first
    setIsSubmitting(true);
    try {
      const account = await getCurrentAccount();
      if (!account) return;
      const idempotencyKey = `idem_claim_sub_${Date.now()}_${Math.random().toString(36).substring(2, 9)}`;
      const submitPayload = {
        sessionId: sessionId!,
        confirmedRevision: summaryEnvelope.revision,
        attested: true as const,
        evidenceIds: session?.requiredEvidenceIds ?? [], // real server evidence IDs, never slot names
      };

      // Invariant: Persist immutable submission to SQLite outbox BEFORE network dispatch
      const outboxId = await enqueueClaimSubmission(
        account.actorId,
        account.tenantId,
        idempotencyKey,
        sessionId!,
        submitPayload
      );

      // Attempt online submit
      try {
        const claim = await apiClient.submitClaim(submitPayload, idempotencyKey);
        // On network acknowledgement, commit outbox 'done' status & server claim ID atomically
        await markOutboxItemCompleted(outboxId, claim.claimId, idempotencyKey, account.actorId);
        router.replace(`/(app)/claims/${claim.claimId}`);
      } catch {
        // If offline or network error, row stays in 'pending' and dispatcher handles background retry
        outboxDispatcher.start(account.actorId);
        router.replace('/(app)/(tabs)');
      }
    } finally {
      setIsSubmitting(false);
    }
  };

  const renderEnvelope = (msg: SessionMessage) => {
    if (msg.kind === 'user') {
      return (
        <View style={[styles.bubble, styles.userBubble]}>
          <Text style={styles.userText}>{msg.text}</Text>
        </View>
      );
    }

    switch (msg.kind) {
      case 'text':
        return (
          <View style={[styles.bubble, styles.agentBubble]}>
            <Text style={styles.agentText}>{msg.text}</Text>
          </View>
        );
      case 'evidence_request':
        return (
          <View style={[styles.bubble, styles.actionCard]}>
            <Text style={styles.cardTitle}>Required Documentation</Text>
            {msg.slots.map((s) => (
              <View key={s.slotId} style={styles.slotRow}>
                <Text style={styles.slotLabel}>• {s.label} {s.required ? '(Required)' : ''}</Text>
                <TouchableOpacity
                  style={styles.uploadBtn}
                  onPress={() => router.push(`/(app)/claims/${sessionId}/evidence`)}
                >
                  <Text style={styles.uploadBtnText}>Capture Evidence</Text>
                </TouchableOpacity>
              </View>
            ))}
          </View>
        );
      case 'summary_card':
        return (
          <View style={[styles.bubble, styles.summaryCard]}>
            <Text style={styles.cardTitle}>Claim Intake Summary (Rev {msg.revision})</Text>
            <Text style={styles.summarySlots}>{JSON.stringify(msg.slots, null, 2)}</Text>
            <TouchableOpacity
              testID="review.attest"
              style={[styles.attestRow, isAttested && styles.attestRowChecked]}
              onPress={() => setIsAttested(!isAttested)}
            >
              <Text style={styles.checkbox}>{isAttested ? '[✓]' : '[ ]'}</Text>
              <Text style={styles.attestText}>{msg.attestationText}</Text>
            </TouchableOpacity>
            <TouchableOpacity
              testID="submit.confirm"
              style={[styles.submitBtn, (!isAttested || isSubmitting || !session?.requiredEvidenceIds?.length) && styles.submitBtnDisabled]}
              disabled={!isAttested || isSubmitting || !session?.requiredEvidenceIds?.length}
              onPress={() => handleOfflineOrOnlineSubmit(msg)}
            >
              <Text style={styles.submitBtnText}>
                {isSubmitting
                  ? 'Submitting...'
                  : session?.requiredEvidenceIds?.length
                  ? 'Submit Official Claim'
                  : 'Upload required evidence first'}
              </Text>
            </TouchableOpacity>
          </View>
        );
      case 'handoff_notice':
        return (
          <View style={[styles.bubble, styles.handoffNotice]}>
            <Text style={styles.handoffText}>{msg.text}</Text>
          </View>
        );
      default:
        return (
          <View style={[styles.bubble, styles.agentBubble]}>
            <Text style={styles.agentText}>{(msg as any).text || (msg as any).kind}</Text>
          </View>
        );
    }
  };

  return (
    <View style={styles.container}>
      <FlatList
        data={session?.messages || []}
        keyExtractor={(item) => item.messageId}
        renderItem={({ item }) => renderEnvelope(item)}
        contentContainerStyle={styles.messageList}
      />

      <View style={styles.inputContainer}>
        <TextInput
          style={styles.input}
          placeholder="Type your response..."
          value={inputText}
          onChangeText={setInputText}
        />
        <TouchableOpacity testID="intake.chat.send" style={styles.sendButton} onPress={handleSend}>
          <Text style={styles.sendButtonText}>Send</Text>
        </TouchableOpacity>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: '#F1F5F9' },
  messageList: { padding: 16, paddingBottom: 24 },
  bubble: { maxWidth: '85%', padding: 14, borderRadius: 12, marginBottom: 12 },
  userBubble: { alignSelf: 'flex-end', backgroundColor: '#1A56DB', borderBottomRightRadius: 2 },
  agentBubble: { alignSelf: 'flex-start', backgroundColor: '#FFFFFF', borderBottomLeftRadius: 2, borderWidth: 1, borderColor: '#E2E8F0' },
  userText: { color: '#FFFFFF', fontSize: 15 },
  agentText: { color: '#0F172A', fontSize: 15 },
  actionCard: { width: '100%', backgroundColor: '#EFF6FF', borderWidth: 1, borderColor: '#BFDBFE' },
  summaryCard: { width: '100%', backgroundColor: '#F0FDF4', borderWidth: 1, borderColor: '#BBF7D0' },
  cardTitle: { fontSize: 16, fontWeight: 'bold', color: '#1E293B', marginBottom: 8 },
  slotRow: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', marginTop: 8 },
  slotLabel: { fontSize: 14, color: '#334155', flex: 1 },
  uploadBtn: { backgroundColor: '#2563EB', paddingVertical: 6, paddingHorizontal: 12, borderRadius: 6 },
  uploadBtnText: { color: '#FFF', fontSize: 13, fontWeight: '600' },
  summarySlots: { backgroundColor: '#FFF', padding: 8, borderRadius: 6, fontSize: 12, fontFamily: 'monospace', color: '#334155', marginBottom: 12 },
  attestRow: { flexDirection: 'row', alignItems: 'center', backgroundColor: '#FEF3C7', padding: 10, borderRadius: 8, marginBottom: 12 },
  attestRowChecked: { backgroundColor: '#DCFCE7' },
  checkbox: { fontSize: 16, fontWeight: 'bold', marginRight: 8 },
  attestText: { fontSize: 13, color: '#1E293B', flex: 1 },
  submitBtn: { backgroundColor: '#16A34A', padding: 14, borderRadius: 8, alignItems: 'center' },
  submitBtnDisabled: { backgroundColor: '#94A3B8' },
  submitBtnText: { color: '#FFF', fontSize: 15, fontWeight: 'bold' },
  handoffNotice: { backgroundColor: '#FEF2F2', borderColor: '#FECACA', borderWidth: 1 },
  handoffText: { color: '#991B1B', fontSize: 14 },
  inputContainer: { flexDirection: 'row', padding: 12, backgroundColor: '#FFFFFF', borderTopWidth: 1, borderColor: '#E2E8F0', alignItems: 'center' },
  input: { flex: 1, height: 44, backgroundColor: '#F8FAFC', borderRadius: 8, paddingHorizontal: 12, borderWidth: 1, borderColor: '#CBD5E1', marginRight: 8 },
  sendButton: { backgroundColor: '#1A56DB', paddingHorizontal: 16, height: 44, justifyContent: 'center', alignItems: 'center', borderRadius: 8 },
  sendButtonText: { color: '#FFF', fontWeight: 'bold' },
});
