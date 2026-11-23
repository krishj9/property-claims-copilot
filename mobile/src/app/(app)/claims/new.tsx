import React, { useState } from 'react';
import { View, Text, TouchableOpacity, Switch, StyleSheet, ScrollView } from 'react-native';
import { useRouter } from 'expo-router';
import { useQuery } from '@tanstack/react-query';
import { apiClient } from '../../../api/client';
import { PolicySnapshot } from '../../../api/generated/client';

export default function NewClaimScreen() {
  const router = useRouter();
  const [selectedPolicyId, setSelectedPolicyId] = useState<string>('');
  const [peril, setPeril] = useState<'fire' | 'wind_hail' | 'water_non_weather' | 'theft' | 'other'>('water_non_weather');
  const [emergency, setEmergency] = useState<boolean>(false);
  const [isSubmitting, setIsSubmitting] = useState<boolean>(false);

  const { data: policies } = useQuery({
    queryKey: ['policies'],
    queryFn: () => apiClient.listPolicies(),
  });

  const handleStartIntake = async () => {
    if (!selectedPolicyId && policies && policies.length > 0) {
      setSelectedPolicyId(policies[0].policyId);
    }
    const policyIdToUse = selectedPolicyId || (policies?.[0]?.policyId ?? '');
    if (!policyIdToUse) return;

    setIsSubmitting(true);
    try {
      const idempotencyKey = `idem_create_session_${Date.now()}_${Math.random().toString(36).substring(2, 9)}`;
      const session = await apiClient.createSession(
        {
          policyId: policyIdToUse,
          peril,
          lossDate: new Date().toISOString().split('T')[0],
          emergency,
        },
        idempotencyKey
      );
      router.replace(`/(app)/claims/${session.sessionId}/chat`);
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <ScrollView style={styles.container} contentContainerStyle={styles.content}>
      <Text style={styles.heading}>Pre-Intake Gate</Text>
      <Text style={styles.subheading}>Select policy and report peril details.</Text>

      <Text style={styles.label}>Select Policy:</Text>
      {policies?.map((p: PolicySnapshot) => (
        <TouchableOpacity
          key={p.policyId}
          style={[styles.policyCard, (selectedPolicyId || policies[0].policyId) === p.policyId && styles.policySelected]}
          onPress={() => setSelectedPolicyId(p.policyId)}
        >
          <Text style={styles.policyId}>{p.policyId} (v{p.version})</Text>
          <Text style={styles.carrier}>Carrier: {p.carrierId}</Text>
        </TouchableOpacity>
      ))}

      <Text style={styles.label}>Select Peril:</Text>
      <View style={styles.perilGroup}>
        {(['water_non_weather', 'wind_hail', 'fire', 'theft', 'other'] as const).map((p) => (
          <TouchableOpacity
            key={p}
            style={[styles.chip, peril === p && styles.chipActive]}
            onPress={() => setPeril(p)}
          >
            <Text style={[styles.chipText, peril === p && styles.chipTextActive]}>{p.replace('_', ' ')}</Text>
          </TouchableOpacity>
        ))}
      </View>

      <View style={styles.switchRow}>
        <Text style={styles.label}>Emergency Situation?</Text>
        <Switch value={emergency} onValueChange={setEmergency} />
      </View>
      {emergency && (
        <Text style={styles.emergencyWarning}>
          Immediate Safety Warning: Please ensure all occupants are safe before proceeding.
        </Text>
      )}

      <TouchableOpacity
        testID="intake.start.continue"
        style={styles.continueBtn}
        disabled={isSubmitting}
        onPress={handleStartIntake}
      >
        <Text style={styles.continueText}>{isSubmitting ? 'Starting...' : 'Continue to Assistant'}</Text>
      </TouchableOpacity>
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: '#F8FAFC' },
  content: { padding: 20 },
  heading: { fontSize: 24, fontWeight: 'bold', color: '#0F172A', marginBottom: 4 },
  subheading: { fontSize: 14, color: '#64748B', marginBottom: 20 },
  label: { fontSize: 15, fontWeight: '600', color: '#334155', marginTop: 16, marginBottom: 8 },
  policyCard: { backgroundColor: '#FFF', padding: 14, borderRadius: 8, borderWidth: 1, borderColor: '#CBD5E1', marginBottom: 8 },
  policySelected: { borderColor: '#1A56DB', backgroundColor: '#EFF6FF' },
  policyId: { fontSize: 16, fontWeight: 'bold', color: '#0F172A' },
  carrier: { fontSize: 12, color: '#64748B' },
  perilGroup: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  chip: { paddingVertical: 8, paddingHorizontal: 12, backgroundColor: '#E2E8F0', borderRadius: 20 },
  chipActive: { backgroundColor: '#1A56DB' },
  chipText: { fontSize: 13, color: '#334155' },
  chipTextActive: { color: '#FFF', fontWeight: 'bold' },
  switchRow: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', marginTop: 20 },
  emergencyWarning: { color: '#DC2626', fontSize: 13, marginTop: 8, fontStyle: 'italic' },
  continueBtn: { backgroundColor: '#1A56DB', padding: 16, borderRadius: 10, alignItems: 'center', marginTop: 32 },
  continueText: { color: '#FFF', fontSize: 16, fontWeight: 'bold' },
});
