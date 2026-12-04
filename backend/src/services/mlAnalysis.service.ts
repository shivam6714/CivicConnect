import fs from 'node:fs/promises';
import path from 'node:path';
import type {
  GrievanceAiAnalysis,
  GrievanceCategory,
  GrievancePriority,
  GrievancePriorityAssessment,
} from '../modules/grievance/grievance.types.js';

const DEFAULT_ML_SERVICE_URL = 'http://localhost:8001';
const ML_REQUEST_TIMEOUT_MS = 15000;
const MAX_REMOTE_IMAGE_BYTES = 5 * 1024 * 1024; // 5 MB

async function loadImageBuffer(imageSource: string): Promise<{ buffer: Buffer; filename: string }> {
  if (imageSource.startsWith('https://') || imageSource.startsWith('http://')) {
    const parsed = new URL(imageSource);
    const isTrustedCloudinary =
      parsed.protocol === 'https:' &&
      (parsed.hostname === 'res.cloudinary.com' || parsed.hostname.endsWith('.cloudinary.com'));
    if (!isTrustedCloudinary) {
      throw new Error(`Untrusted remote image URL host: ${parsed.hostname}`);
    }

    const res = await fetch(imageSource, { signal: AbortSignal.timeout(10000) });
    if (!res.ok) {
      throw new Error(`Failed to fetch remote image (${res.status})`);
    }
    const contentLength = Number(res.headers.get('content-length') || 0);
    if (contentLength > MAX_REMOTE_IMAGE_BYTES) {
      throw new Error(`Remote image exceeds ${MAX_REMOTE_IMAGE_BYTES} byte limit.`);
    }
    const arrayBuf = await res.arrayBuffer();
    if (arrayBuf.byteLength > MAX_REMOTE_IMAGE_BYTES) {
      throw new Error(`Remote image exceeds ${MAX_REMOTE_IMAGE_BYTES} byte limit.`);
    }
    const filename = path.basename(parsed.pathname) || 'complaint-image.jpg';
    return { buffer: Buffer.from(arrayBuf), filename };
  }

  const buffer = await fs.readFile(imageSource);
  return { buffer, filename: path.basename(imageSource) };
}

interface FastApiAnalysisResponse {
  status: string;
  model: string;
  model_version: string;
  suggested_category: GrievanceCategory;
  category_scores: Record<string, number>;
  description_image_similarity: number;
  description_category_similarity: number;
  category_margin: number;
  is_category_match: boolean;
  is_ambiguous: boolean;
  review_required: boolean;
}

/**
 * Calls the FastAPI ML service to analyze a locally stored complaint image,
 * description, and citizen-selected category using CLIP.
 *
 * Never throws: returns status 'unavailable' or 'failed' if the ML service
 * cannot be reached or returns an error, so complaint submission is never blocked.
 */
export async function analyzeComplaintWithClip(
  localImagePath: string,
  description: string,
  selectedCategory: GrievanceCategory
): Promise<GrievanceAiAnalysis> {
  const mlBaseUrl = (process.env.ML_SERVICE_URL || DEFAULT_ML_SERVICE_URL).replace(/\/$/, '');
  const endpoint = `${mlBaseUrl}/api/v1/analyze-complaint`;
  const analyzedAt = new Date().toISOString();

  try {
    const { buffer: imageBuffer, filename } = await loadImageBuffer(localImagePath);

    const formData = new FormData();
    formData.append('image', new Blob([new Uint8Array(imageBuffer)]), filename);
    formData.append('description', description);
    formData.append('selected_category', selectedCategory);

    const response = await fetch(endpoint, {
      method: 'POST',
      body: formData,
      signal: AbortSignal.timeout(ML_REQUEST_TIMEOUT_MS),
    });

    if (!response.ok) {
      console.warn(`[ML Analysis] Service returned HTTP ${response.status} for ${endpoint}`);
      return {
        status: 'failed',
        analyzedAt,
      };
    }

    const data = (await response.json()) as FastApiAnalysisResponse;

    return {
      status: 'completed',
      model: data.model,
      modelVersion: data.model_version,
      suggestedCategory: data.suggested_category,
      categoryScores: data.category_scores,
      descriptionImageSimilarity: data.description_image_similarity,
      descriptionCategorySimilarity: data.description_category_similarity,
      categoryMargin: data.category_margin,
      isCategoryMatch: data.is_category_match,
      isAmbiguous: data.is_ambiguous,
      reviewRequired: data.review_required,
      analyzedAt,
    };
  } catch (error) {
    const message = error instanceof Error ? error.message : 'Unknown error';
    console.warn(`[ML Analysis] Unavailable (${endpoint}): ${message}`);
    return {
      status: 'unavailable',
      analyzedAt,
    };
  }
}

interface FastApiPriorityResponse {
  status: string;
  suggested_priority: GrievancePriority;
  priority_reason: string;
  severity_indicators: string[];
  safety_risk: 'LOW' | 'MODERATE' | 'HIGH' | 'SEVERE';
  reliability: 'LOW' | 'MODERATE';
  review_required: boolean;
  model: string;
  model_version: string;
}

/**
 * Calls the FastAPI ML service to assess complaint priority.
 * Supports optional local image + text, or text-only if no image is present.
 * Never throws: returns status 'unavailable' or 'failed' if ML service is unreachable.
 */
export async function assessComplaintPriority(
  description: string,
  selectedCategory: GrievanceCategory,
  localImagePath?: string
): Promise<GrievancePriorityAssessment> {
  const mlBaseUrl = (process.env.ML_SERVICE_URL || DEFAULT_ML_SERVICE_URL).replace(/\/$/, '');
  const endpoint = `${mlBaseUrl}/api/v1/assess-priority`;
  const analyzedAt = new Date().toISOString();

  try {
    const formData = new FormData();
    formData.append('description', description);
    formData.append('selected_category', selectedCategory);

    if (localImagePath) {
      const { buffer: imageBuffer, filename } = await loadImageBuffer(localImagePath);
      formData.append('image', new Blob([new Uint8Array(imageBuffer)]), filename);
    }

    const response = await fetch(endpoint, {
      method: 'POST',
      body: formData,
      signal: AbortSignal.timeout(ML_REQUEST_TIMEOUT_MS),
    });

    if (!response.ok) {
      console.warn(`[ML Priority] Service returned HTTP ${response.status} for ${endpoint}`);
      return {
        status: 'failed',
        priorityReviewStatus: 'PENDING',
        analyzedAt,
      };
    }

    const data = (await response.json()) as FastApiPriorityResponse;

    return {
      status: 'completed',
      aiSuggestedPriority: data.suggested_priority,
      priorityReason: data.priority_reason,
      severityIndicators: data.severity_indicators,
      safetyRisk: data.safety_risk,
      reliability: data.reliability,
      reviewRequired: data.review_required,
      model: data.model,
      modelVersion: data.model_version,
      priorityReviewStatus: 'PENDING',
      analyzedAt,
    };
  } catch (error) {
    const message = error instanceof Error ? error.message : 'Unknown error';
    console.warn(`[ML Priority] Unavailable (${endpoint}): ${message}`);
    return {
      status: 'unavailable',
      priorityReviewStatus: 'PENDING',
      analyzedAt,
    };
  }
}
