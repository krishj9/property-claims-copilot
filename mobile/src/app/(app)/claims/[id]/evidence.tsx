import React, { useRef, useState } from 'react';
import { View, Text, TouchableOpacity, StyleSheet, ActivityIndicator } from 'react-native';
import { useLocalSearchParams, useRouter } from 'expo-router';
import * as DocumentPicker from 'expo-document-picker';
import * as Crypto from 'expo-crypto';
import { apiClient } from '../../../../api/client';
import { Problem } from '../../../../api/generated/client';

type UiStatus = 'idle' | 'hashing' | 'uploading' | 'scanning' | 'accepted' | 'rejected' | 'error';

async function sha256Hex(uri: string): Promise<string> {
  const bytes = await (await fetch(uri)).arrayBuffer();
  const digest = await Crypto.digest(Crypto.CryptoDigestAlgorithm.SHA256, bytes);
  return Array.from(new Uint8Array(digest))
    .map((b) => b.toString(16).padStart(2, '0'))
    .join('');
}

export default function EvidenceScreen() {
  const { id: sessionId, slotId: slotParam } = useLocalSearchParams<{ id: string; slotId?: string }>();
  const slotId = slotParam || 'damage_photo';
  const router = useRouter();
  const [status, setStatus] = useState<UiStatus>('idle');
  const [fileName, setFileName] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  // One Idempotency-Key per logical file (keyed by its SHA-256), reused on every retry.
  const keyBySha = useRef<Record<string, string>>({});
  const lastAsset = useRef<DocumentPicker.DocumentPickerAsset | null>(null);

  const upload = async (asset: DocumentPicker.DocumentPickerAsset) => {
    try {
      setFileName(asset.name);
      setMessage(null);
      setStatus('hashing');
      const sha256 = await sha256Hex(asset.uri); // real checksum of the real bytes
      if (!keyBySha.current[sha256]) {
        keyBySha.current[sha256] = `idem_evi_${Date.now()}_${Math.random().toString(36).slice(2, 10)}`;
      }

      setStatus('uploading');
      let evidence = await apiClient.uploadSessionEvidence(
        sessionId!,
        { uri: asset.uri, name: asset.name, type: asset.mimeType || 'image/jpeg' },
        { slotId, sha256, source: 'files' },
        keyBySha.current[sha256]
      );

      // HTTP 201 is NOT acceptance: act on the server-reported status.
      for (let i = 0; i < 10 && (evidence.status === 'received' || evidence.status === 'scanning'); i++) {
        setStatus('scanning');
        await new Promise((r) => setTimeout(r, 1000));
        evidence = await apiClient.getSessionEvidence(sessionId!, evidence.evidenceId);
      }

      if (evidence.status === 'accepted') {
        setStatus('accepted');
      } else if (evidence.status === 'rejected') {
        setStatus('rejected');
        setMessage('The server rejected this file (checksum or safety check). Choose the file again.');
      } else {
        setStatus('error');
        setMessage('Still scanning. Retry to check again.');
      }
    } catch (e) {
      const problem = e as Partial<Problem>;
      setStatus('error');
      setMessage(problem?.detail || problem?.title || 'Upload failed. You can retry the whole file.');
    }
  };

  const handlePick = async () => {
    const result = await DocumentPicker.getDocumentAsync({
      type: ['image/jpeg', 'image/png', 'application/pdf'],
      copyToCacheDirectory: true,
    });
    if (result.canceled || !result.assets || result.assets.length === 0) return;
    lastAsset.current = result.assets[0];
    await upload(result.assets[0]);
  };

  const handleRetry = async () => {
    // Whole-file retry only (no offsets); same file => same Idempotency-Key.
    if (lastAsset.current) await upload(lastAsset.current);
    else await handlePick();
  };

  const busy = status === 'hashing' || status === 'uploading' || status === 'scanning';

  return (
    <View style={styles.container}>
      <Text style={styles.title}>Evidence Capture</Text>
      <Text style={styles.subtitle}>Upload damage photo (JPEG, PNG, PDF up to 10 MiB)</Text>
      {fileName && <Text style={styles.fileName}>Selected: {fileName}</Text>}

      {status === 'idle' && (
        <TouchableOpacity testID="evidence.capture" style={styles.btn} onPress={handlePick}>
          <Text style={styles.btnText}>Select File or Capture Photo</Text>
        </TouchableOpacity>
      )}

      {busy && (
        <View style={styles.loadingBox}>
          <ActivityIndicator size="large" color="#1A56DB" />
          <Text style={styles.statusText}>
            {status === 'hashing' ? 'Computing checksum...' : status === 'uploading' ? 'Uploading...' : 'Scanning...'}
          </Text>
        </View>
      )}

      {status === 'accepted' && (
        <View style={styles.successBox}>
          <Text testID="evidence.accepted" style={styles.acceptedBadge}>✓ Evidence Accepted</Text>
          <TouchableOpacity style={[styles.btn, styles.backBtn]} onPress={() => router.back()}>
            <Text style={styles.btnText}>Return to Chat</Text>
          </TouchableOpacity>
        </View>
      )}

      {(status === 'rejected' || status === 'error') && (
        <View style={styles.errorBox}>
          <Text style={styles.errorText}>{message}</Text>
          <TouchableOpacity testID="evidence.retry" style={[styles.btn, styles.retryBtn]} onPress={handleRetry}>
            <Text style={styles.btnText}>Retry Upload</Text>
          </TouchableOpacity>
        </View>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, padding: 24, backgroundColor: '#F8FAFC', justifyContent: 'center', alignItems: 'center' },
  title: { fontSize: 24, fontWeight: 'bold', color: '#0F172A', marginBottom: 8 },
  subtitle: { fontSize: 14, color: '#64748B', textAlign: 'center', marginBottom: 24 },
  fileName: { fontSize: 14, color: '#334155', marginBottom: 16, fontWeight: '500' },
  btn: { backgroundColor: '#1A56DB', paddingVertical: 14, paddingHorizontal: 24, borderRadius: 10, width: '100%', alignItems: 'center' },
  btnText: { color: '#FFF', fontSize: 16, fontWeight: 'bold' },
  loadingBox: { alignItems: 'center' },
  statusText: { marginTop: 12, fontSize: 14, color: '#64748B' },
  successBox: { width: '100%', alignItems: 'center' },
  acceptedBadge: { fontSize: 18, fontWeight: 'bold', color: '#16A34A', marginBottom: 16 },
  backBtn: { backgroundColor: '#16A34A' },
  errorBox: { width: '100%', alignItems: 'center' },
  errorText: { fontSize: 15, fontWeight: '600', color: '#DC2626', marginBottom: 16, textAlign: 'center' },
  retryBtn: { backgroundColor: '#DC2626' },
});
