from common_func.client_data import get_db_connection
import aiomysql
from typing import Optional, List, Dict, Any
import json

async def insert_product_record(json_path: str, inoutdoor: str, led_type: str):
    """
    插入数据到LED表,前端无需理会，用于产品数据初始化写入mysql
    """
    try:
        # 读取JSON数据
        with open(json_path, 'r', encoding='utf-8') as f:
            products = json.load(f)
        
        # 如果JSON是对象而非数组，需要调整
        if isinstance(products, dict):
            products = products.get('data', [])  # 根据实际JSON结构调整
        
        # 定义映射到表字段的JSON键名
        FIELD_MAPPING = {
            'model': 'model',
            'pixel_pitch': 'Pixel Pitch',
            'cabinets_size': 'Cabinets Size',
            'usd_sqm_ex': 'FOB USD/sqm'
        }
        
        async with get_db_connection() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                
                # 插入SQL
                insert_sql = """
                    INSERT INTO LED (
                        model, 
                        performance, 
                        pixel_pitch, 
                        in_out, 
                        type, 
                        cabinets_size, 
                        usd_sqm_ex, 
                        usd_sqm_ch, 
                        args
                    ) VALUES (
                        %s, %s, %s, %s, %s, %s, %s, %s, %s
                    )
                """
                
                success_count = 0
                fail_count = 0
                
                for product in products:
                    try:
                        # 提取映射字段的值
                        model = product.get(FIELD_MAPPING['model'], '')
                        performance = model.split('-')[0] if model else 'TW11'
                        pixel_pitch = product.get(FIELD_MAPPING['pixel_pitch'], '')
                        cabinets_size = product.get(FIELD_MAPPING['cabinets_size'], '').strip()
                        usd_sqm_ex = product.get(FIELD_MAPPING['usd_sqm_ex'])
                        
                        # 动态构建args：所有不在映射表中的字段都放入args
                        mapped_keys = set(FIELD_MAPPING.values())
                        args = {}
                        for key, value in product.items():
                            if key not in mapped_keys and value is not None:
                                # 将key转换为适合JSON的格式（去掉空格和特殊字符，但保留可读性）
                                args[key] = value
                        
                        # 执行插入
                        await cursor.execute(insert_sql, (
                            model,
                            performance,
                            pixel_pitch,
                            inoutdoor,      # in_out固定为indoor
                            led_type,       # type固定为fixed
                            cabinets_size,
                            usd_sqm_ex,
                            usd_sqm_ex,    # usd_sqm_ch暂时和usd_sqm_ex一样
                            json.dumps(args, ensure_ascii=False)  # args转为JSON字符串
                        ))
                        success_count += 1
                        print(f"✅ 成功插入: {model}")
                        
                    except Exception as e:
                        fail_count += 1
                        print(f"❌ 插入失败 {product.get('model', 'unknown')}: {e}")
                        continue
                
                # 提交事务
                await connection.commit()
                print(f"\n📊 插入完成！成功: {success_count}条，失败: {fail_count}条")
                return True
                
    except FileNotFoundError:
        print("❌ 错误: 找不到 indoor_fixed.json 文件")
        return False
    except json.JSONDecodeError as e:
        print(f"❌ 错误: JSON解析失败 - {e}")
        return False
    except Exception as e:
        print(f"❌ 插入记录失败: {e}")
        return False
    

async def query_products(
    performance: Optional[str] = None,
    in_out: Optional[str] = None,
    type: Optional[str] = None,
    model: Optional[str] = None,  # 新增：支持按型号精确查询
    limit: int = 100,
    offset: int = 0,
) -> List[Dict[str, Any]]:
    """
    灵活查询LED产品，支持三个参数的任意组合
    
    Args:
        performance: 性能等级 (TW11/TW21/TW31)，可选
        in_out: 室内外 (indoor/outdoor)，可选
        type: 类型 (fixed/rental)，可选
        model: 产品型号，可选（精确匹配）
        limit: 返回记录数限制
        offset: 分页偏移量
        sort_by: 排序字段
        sort_order: 排序方式 (asc/desc)
    
    Returns:
        产品列表，每个产品包含所有字段（包括解析后的args）
    """
    try:
        async with get_db_connection() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                
                # 基础查询SQL
                base_sql = "SELECT * FROM LED"
                conditions = []
                params = []
                
                # 动态构建WHERE条件（只添加非空的参数）
                if performance is not None and performance.strip():
                    conditions.append("performance = %s")
                    params.append(performance.strip())
                
                if in_out is not None and in_out.strip():
                    conditions.append("in_out = %s")
                    params.append(in_out.strip())
                
                if type is not None and type.strip():
                    conditions.append("type = %s")
                    params.append(type.strip())
                
                if model is not None and model.strip():
                    conditions.append("model = %s")
                    params.append(model.strip())
                
                # 组合SQL
                if conditions:
                    sql = base_sql + " WHERE " + " AND ".join(conditions)
                else:
                    sql = base_sql
                
                
                # 添加分页
                sql += " LIMIT %s OFFSET %s"
                params.extend([limit, offset])
                
                # 执行查询
                await cursor.execute(sql, params)
                results = await cursor.fetchall()
                
                # 解析args字段（从JSON字符串转为字典）
                for product in results:
                    if product.get('args'):
                        try:
                            if isinstance(product['args'], str):
                                product['args'] = json.loads(product['args'])
                        except json.JSONDecodeError:
                            product['args'] = {}
                    else:
                        product['args'] = {}
                
                return results
                
    except Exception as e:
        print(f"❌ 查询产品失败: {e}")
        return []


async def count_products(
    performance: Optional[str] = None,
    in_out: Optional[str] = None,
    type: Optional[str] = None
) -> int:
    """
    统计符合条件的产品总数（用于分页）
    
    Args:
        performance: 性能等级，可选
        in_out: 室内外，可选
        type: 类型，可选
    
    Returns:
        产品总数
    """
    try:
        async with get_db_connection() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                
                base_sql = "SELECT COUNT(*) as total FROM LED"
                conditions = []
                params = []
                
                if performance is not None and performance.strip():
                    conditions.append("performance = %s")
                    params.append(performance.strip())
                
                if in_out is not None and in_out.strip():
                    conditions.append("in_out = %s")
                    params.append(in_out.strip())
                
                if type is not None and type.strip():
                    conditions.append("type = %s")
                    params.append(type.strip())
                
                if conditions:
                    sql = base_sql + " WHERE " + " AND ".join(conditions)
                else:
                    sql = base_sql
                
                await cursor.execute(sql, params)
                result = await cursor.fetchone()
                return result['total'] if result else 0
                
    except Exception as e:
        print(f"❌ 统计产品失败: {e}")
        return 0


async def get_filter_options() -> Dict[str, List[str]]:
    """
    获取所有可用的筛选选项（用于前端下拉菜单）
    
    Returns:
        包含所有可选值的字典
    """
    try:
        async with get_db_connection() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                
                result = {}
                
                # 获取所有performance值
                await cursor.execute("SELECT DISTINCT performance FROM LED ORDER BY performance")
                rows = await cursor.fetchall()
                result['performances'] = [row['performance'] for row in rows if row['performance']]
                
                # 获取所有in_out值
                await cursor.execute("SELECT DISTINCT in_out FROM LED ORDER BY in_out")
                rows = await cursor.fetchall()
                result['in_outs'] = [row['in_out'] for row in rows if row['in_out']]
                
                # 获取所有type值
                await cursor.execute("SELECT DISTINCT type FROM LED ORDER BY type")
                rows = await cursor.fetchall()
                result['types'] = [row['type'] for row in rows if row['type']]
                
                return result
                
    except Exception as e:
        print(f"❌ 获取筛选选项失败: {e}")
        return {'performances': [], 'in_outs': [], 'types': []}