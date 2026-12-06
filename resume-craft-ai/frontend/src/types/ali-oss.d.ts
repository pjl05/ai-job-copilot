declare module 'ali-oss' {
  interface PutObjectOptions {
    progress?: (percentage: number, checkpoint: unknown, res: unknown) => void
    [key: string]: unknown
  }
  interface PutObjectResult {
    name: string
    url: string
    res: { status: number; headers: Record<string, string> }
    [key: string]: unknown
  }
  interface OSSConfig {
    region?: string
    bucket?: string
    endpoint?: string
    accessKeyId?: string
    accessKeySecret?: string
    stsToken?: string
    secure?: boolean
    [key: string]: unknown
  }
  class OSS {
    constructor(config: OSSConfig)
    put(name: string, file: File | Blob | Buffer | string, options?: PutObjectOptions): Promise<PutObjectResult>
  }
  export default OSS
}
