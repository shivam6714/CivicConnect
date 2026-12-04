import { v2 as cloudinary } from 'cloudinary';
import type { IStorageProvider } from './storage.interface.js';

export class CloudinaryStorageProvider implements IStorageProvider {
  private readonly folder: string;

  constructor() {
    const cloudName = process.env.CLOUDINARY_CLOUD_NAME?.trim();
    const apiKey = process.env.CLOUDINARY_API_KEY?.trim();
    const apiSecret = process.env.CLOUDINARY_API_SECRET?.trim();

    if (!cloudName || !apiKey || !apiSecret) {
      throw new Error(
        'Configuration Error: CLOUDINARY_CLOUD_NAME, CLOUDINARY_API_KEY, and CLOUDINARY_API_SECRET must be set when STORAGE_PROVIDER=cloudinary.'
      );
    }

    cloudinary.config({
      cloud_name: cloudName,
      api_key: apiKey,
      api_secret: apiSecret,
      secure: true,
    });

    this.folder = process.env.CLOUDINARY_FOLDER?.trim() || 'civicconnect/evidence';
  }

  async uploadFile(
    file: Parameters<IStorageProvider['uploadFile']>[0]
  ): ReturnType<IStorageProvider['uploadFile']> {
    const result = await new Promise<{ secure_url: string; public_id: string; bytes?: number }>(
      (resolve, reject) => {
        const stream = cloudinary.uploader.upload_stream(
          {
            folder: this.folder,
            resource_type: 'image',
          },
          (error, uploadResult) => {
            if (error || !uploadResult) {
              reject(error || new Error('Cloudinary upload failed without a result.'));
              return;
            }
            resolve(uploadResult);
          }
        );

        stream.end(file.buffer);
      }
    );

    const filename = result.public_id.split('/').pop() || file.originalname;

    return {
      url: result.secure_url,
      key: result.public_id,
      filename,
      size: result.bytes ?? file.size,
      mimetype: file.mimetype,
    };
  }
}
