import request from '@/utils/request'
import {
  ProductCreateSchema, ProductFilterOptionListSchema, ProductListResponseSchema, ProductResponseSchema, ProductModuleCreateSchema, ProductModuleResponseSchema, ProductModuleUpdateSchema, ProductUpdateSchema,
  type ProductCreate, type ProductFilterOption, type ProductModuleCreate, type ProductModuleResponse, type ProductModuleUpdate, type ProductResponse, type ProductUpdate,
} from '@/schemas/product'

const productApi = {
  async list(isActive?: boolean): Promise<ProductResponse[]> {
    const params = isActive === undefined ? undefined : { is_active: isActive }
    return ProductListResponseSchema.parse(await request.get<ProductResponse[]>('/v1/products/', { params }))
  },
  /** 列表筛选面板用：当前团队启用中的产品；失败不弹提示，由调用方决定降级。 */
  async listFilterOptions(): Promise<ProductFilterOption[]> {
    return ProductFilterOptionListSchema.parse(await request.get<ProductFilterOption[]>('/v1/filter-options/products', { skipErrorNotification: true }))
  },
  async get(publicId: string): Promise<ProductResponse> {
    return ProductResponseSchema.parse(await request.get<ProductResponse>(`/v1/products/${publicId}`))
  },
  async create(data: ProductCreate): Promise<ProductResponse> {
    return ProductResponseSchema.parse(await request.post<ProductResponse>('/v1/products/', ProductCreateSchema.parse(data)))
  },
  async update(publicId: string, data: ProductUpdate): Promise<ProductResponse> {
    return ProductResponseSchema.parse(await request.put<ProductResponse>(`/v1/products/${publicId}`, ProductUpdateSchema.parse(data)))
  },
  async delete(publicId: string): Promise<void> {
    // DELETE endpoints return 204 with no response body to parse.
    // eslint-disable-next-line crmwolf/require-zod-schema
    await request.delete(`/v1/products/${publicId}`)
  },
  async createModule(productId: string, data: ProductModuleCreate): Promise<ProductModuleResponse> {
    return ProductModuleResponseSchema.parse(await request.post<ProductModuleResponse>(`/v1/products/${productId}/modules`, ProductModuleCreateSchema.parse(data)))
  },
  async updateModule(productId: string, moduleId: string, data: ProductModuleUpdate): Promise<ProductModuleResponse> {
    return ProductModuleResponseSchema.parse(await request.put<ProductModuleResponse>(`/v1/products/${productId}/modules/${moduleId}`, ProductModuleUpdateSchema.parse(data)))
  },
  async deleteModule(productId: string, moduleId: string): Promise<void> {
    // DELETE endpoints return 204 with no response body to parse.
    // eslint-disable-next-line crmwolf/require-zod-schema
    await request.delete(`/v1/products/${productId}/modules/${moduleId}`)
  },
}

export default productApi
