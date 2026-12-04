import json
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Dict, Any, Optional
import aiomysql
from common_func.pmodels import QuotationCreate, LEDOutput
from common_func.client_data import get_db_connection
from common_func.product_data import query_products
import re
import math
from pathlib import Path
import openpyxl
import copy
from openpyxl.cell.cell import MergedCell


class QuotationService:
    """报价单服务类 - 静态方法"""

    # ---- Excel 下载目录 ----
    EXPORT_DIR = Path("./exports/quotation")
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _parse_cabinet_size(size_str: str):
        """
        解析箱体尺寸字符串
        输入："640mm*480mm"
        输出：(0.64, 0.48)  单位：米
        """
        numbers = re.findall(r'(\d+(?:\.\d+)?)', size_str)
        if len(numbers) >= 2:
            length_m = float(numbers[0]) / 1000
            height_m = float(numbers[1]) / 1000
            return length_m, height_m
        return None, None

    @staticmethod
    def led_calculator(length: float, height: float, square_price: Decimal, cabinets_size: str) -> Dict[str, Any]:
        """
        计算单个LED显示屏需要的箱体数量和总价格

        Args:
            length: 客户要求的显示屏长度（米）
            height: 客户要求的显示屏高度（米）
            square_price: 每平方米单价（USD）
            cabinets_size: 箱体尺寸字符串，如 "640mm*480mm"

        Returns:
            {
                cb_length, cb_height,        # 单个箱体尺寸（米）
                cb_length_count, cb_height_count,  # 长/高方向箱体数量
                cb_counts,                    # 总箱体数量
                real_length, real_height,     # 实际显示屏尺寸（米）
                real_area,                    # 实际面积（平方米）
                total_price                   # 总价（USD）
            }
        """
        cb_length, cb_height = QuotationService._parse_cabinet_size(cabinets_size)
        if cb_length is None or cb_height is None:
            raise ValueError(f"无法解析箱体尺寸: {cabinets_size}")

        # 计算箱体个数（向下取整，最少1个）
        cb_length_count = math.floor(length / cb_length)
        cb_height_count = math.floor(height / cb_height)
        if cb_height_count == 0:
            cb_height_count = 1
        if cb_length_count == 0:
            cb_length_count = 1

        cb_counts = cb_length_count * cb_height_count
        real_length = cb_length_count * cb_length
        real_height = cb_height_count * cb_height
        real_area = real_length * real_height

        # 总价 = 实际面积 × 单价，保留两位小数
        total_price = round(Decimal(str(real_area)) * square_price, 2)

        return {
            "cb_length": cb_length,
            "cb_height": cb_height,
            "cb_length_count": cb_length_count,
            "cb_height_count": cb_height_count,
            "cb_counts": cb_counts,
            "real_length": round(real_length, 4),
            "real_height": round(real_height, 4),
            "real_area": round(real_area, 4),
            "total_price": float(total_price),
        }

    @staticmethod
    async def _calculate_led_for_quotation(model: str, length: float, height: float) -> Optional[LEDOutput]:
        """
        根据产品型号 + 客户需求尺寸，从数据库查询产品信息并计算LEDOutput
        """
        products = await query_products(model=model, limit=1, offset=0)
        if not products:
            return None

        product = products[0]
        square_price = Decimal(str(product.get("usd_sqm_ex", 0)))
        cabinets_size = product.get("cabinets_size", "")

        result = QuotationService.led_calculator(
            length=length,
            height=height,
            square_price=square_price,
            cabinets_size=cabinets_size,
        )

        # 构建 args: 包含产品关键参数 + LED尺寸描述
        args = {
            "pixel_pitch": product.get("pixel_pitch", ""),
            "cabinets_size": cabinets_size,
            "led_size": f"{length}m×{height}m",
        }
        # 合并产品原始 args 中的其他参数
        product_args = product.get("args", {})
        if isinstance(product_args, dict):
            for k, v in product_args.items():
                if k not in args:
                    args[k] = v

        return LEDOutput(
            model=product["model"],
            qty=result["cb_counts"],
            square_price=square_price,
            subtotal=Decimal(str(result["total_price"])),
            args=args,
        )

    @staticmethod
    async def create_quotation_with_excel(data: QuotationCreate) -> Dict[str, Any]:
        """
        创建报价单并生成Excel（先生成Excel，再插入数据库）
        返回：报价单ID、编号、Excel文件名、总金额
        """
        # 1. 生成Excel文件
        excel_filename = await QuotationService._generate_excel_from_data(data)

        # 2. 插入数据库
        #db_result = await QuotationService._insert_quotation(data)

        return {
            #**db_result,
            "excel_filename": excel_filename,
        }

    @staticmethod
    async def _generate_excel_from_data(data: QuotationCreate) -> str:
        """
        基于模板文件生成Excel报价单
        Body区域动态扩展，不影响表头表尾
        返回文件名（不含路径）
        """
        
        # 1. 加载模板
        template_path = Path("./LED1_1.xlsx")
        if not template_path.exists():
            raise FileNotFoundError(f"模板文件不存在: {template_path}")

        wb = openpyxl.load_workbook(template_path)
        ws = wb.active

        # 2. 日期和报价单号
        today = datetime.now()
        today_str = today.strftime("%Y-%m-%d")
        a_month_later = today + timedelta(days=30)
        a_month_later_str = a_month_later.strftime("%Y-%m-%d")
        quotation_no = QuotationService._generate_quotation_no()


        # 3. 客户信息
        ws['B6'] = data.customer_info.name
        ws['B7'] = data.customer_info.phone
        ws['B8'] = data.customer_info.email
        ws['B9'] = data.customer_info.company or ''

        # 4. 销售员信息
        ws['F6'] = data.sales_info.name
        ws['F7'] = data.sales_info.phone
        ws['F8'] = data.sales_info.email

        # 5. 头部
        ws['F2'] = today_str
        ws['F3'] = a_month_later_str  
        ws['F4'] = quotation_no

        # 6. LED 产品信息 - Body区域动态扩展
        BODY_START_ROW = 12      # Body第一行
        BODY_TEMPLATE_ROW = 12   # 模板行（用于复制格式）
        FOOTER_START_ROW = 13    # 表尾开始行
        FOOTER_END_ROW = 18      # 表尾结束行
        
        all_leds = data.leds or []
        all_lcds = data.lcds or []
        all_controllers = data.controllers or []

        subtotals = []

        # 先保存表尾的所有信息（包括合并单元格）
        footer_data = {}
        footer_merged_cells = []
        
        # 保存表尾单元格内容、样式、行高（只保存左上角单元格的值，跳过MergedCell）
        for row in range(FOOTER_START_ROW, FOOTER_END_ROW + 1):
            footer_data[row] = {
                'height': ws.row_dimensions[row].height,
                'cells': {}
            }
            for col in range(1, ws.max_column + 1):
                cell = ws.cell(row=row, column=col)
                # 跳过合并单元格中的非主单元格
                if isinstance(cell, MergedCell):
                    footer_data[row]['cells'][col] = None
                    continue
                
                footer_data[row]['cells'][col] = {
                    'value': cell.value,
                    'font': copy.copy(cell.font),
                    'border': copy.copy(cell.border),
                    'fill': copy.copy(cell.fill),
                    'number_format': cell.number_format,
                    'alignment': copy.copy(cell.alignment),
                }
        
        # 保存表尾区域的合并单元格
        for merged_range in list(ws.merged_cells.ranges):
            if FOOTER_START_ROW <= merged_range.min_row <= FOOTER_END_ROW:
                footer_merged_cells.append({
                    'min_row': merged_range.min_row,
                    'min_col': merged_range.min_col,
                    'max_row': merged_range.max_row,
                    'max_col': merged_range.max_col
                })
        
        # 删除旧表尾的合并单元格（从后往前删除，避免索引问题）
        cells_to_unmerge = []
        for merged_range in ws.merged_cells.ranges:
            if FOOTER_START_ROW <= merged_range.min_row <= FOOTER_END_ROW:
                cells_to_unmerge.append(str(merged_range))
        
        for merged_cell in cells_to_unmerge:
            try:
                ws.unmerge_cells(merged_cell)
            except:
                pass
        
        # 计算Body需要多少行 (LEDs + LCDs + Controllers)
        needed_body_rows = len(all_leds) + len(all_lcds) + len(all_controllers)
        if needed_body_rows == 0:
            needed_body_rows = 1  # 至少保留1行
        
        # 计算表尾的新位置
        new_footer_start = BODY_START_ROW + needed_body_rows
        
        # 如果Body需要更多行，复制模板行格式
        if needed_body_rows > 1:
            # 获取模板行的行高
            template_row_height = ws.row_dimensions[BODY_TEMPLATE_ROW].height

            for i in range(1, needed_body_rows):
                new_row = BODY_START_ROW + i

                # 设置行高与模板行一致
                if template_row_height:
                    ws.row_dimensions[new_row].height = template_row_height
                    
                # 复制模板行的格式
                for col in range(1, ws.max_column + 1):
                    source_cell = ws.cell(row=BODY_TEMPLATE_ROW, column=col)
                    target_cell = ws.cell(row=new_row, column=col)
                    
                    # 确保target_cell不是MergedCell
                    if not isinstance(target_cell, MergedCell):
                        target_cell.font = copy.copy(source_cell.font)
                        target_cell.border = copy.copy(source_cell.border)
                        target_cell.fill = copy.copy(source_cell.fill)
                        target_cell.number_format = source_cell.number_format
                        target_cell.alignment = copy.copy(source_cell.alignment)
        
        # 填充 LED 产品数据
        row_idx = 0
        for i, led in enumerate(all_leds):
            current_row = BODY_START_ROW + row_idx
            row_idx += 1
            ws.cell(row=current_row, column=1, value=row_idx)
            ws.cell(row=current_row, column=2, value='LED Video Wall')
            ws.cell(row=current_row, column=3, value=led.model)
            # led.args 转为键值对格式（每行 "key: value"），方便阅读
            led_args_str = ''
            if led.args:
                led_args_str = '\n'.join(f"{k}: {v}" for k, v in led.args.items())
            ws.cell(row=current_row, column=4, value=led_args_str)
            ws.cell(row=current_row, column=5, value=led.qty)
            length_m, height_m = QuotationService._parse_cabinet_size(led.args.get('cabinets_size', '500mm*500mm'))
            unit_price = float(led.square_price) * length_m * height_m if length_m and height_m else float(led.square_price)
            unit_price = round(unit_price, 2)
            ws.cell(row=current_row, column=6, value=unit_price)
            ws.cell(row=current_row, column=7, value=round(unit_price * led.qty, 2))
            subtotals.append(round(unit_price * led.qty, 2))

        # 填充 LCD 产品数据（紧跟 LED 之后）
        for lcd in all_lcds:
            current_row = BODY_START_ROW + row_idx
            row_idx += 1
            ws.cell(row=current_row, column=1, value=row_idx)
            ws.cell(row=current_row, column=2, value=lcd.lcd_type or 'LCD Product')
            ws.cell(row=current_row, column=3, value=lcd.model)
            ws.cell(row=current_row, column=4, value=lcd.spec or '')
            ws.cell(row=current_row, column=5, value=lcd.qty)
            ws.cell(row=current_row, column=6, value=float(lcd.unit_price))
            ws.cell(row=current_row, column=7, value=float(lcd.subtotal))
            subtotals.append(float(lcd.subtotal))
        
        # 填充控制器产品数据（紧跟 LCD 之后）
        for ctrl in all_controllers:
            current_row = BODY_START_ROW + row_idx
            row_idx += 1
            ws.cell(row=current_row, column=1, value=row_idx)
            # 列B: 优先用 ctrl_type，否则从 spec 中提取 Type（数字标牌产品）
            col_b = 'Controller'
            if hasattr(ctrl, 'ctrl_type') and ctrl.ctrl_type:
                col_b = ctrl.ctrl_type
            elif hasattr(ctrl, 'spec') and ctrl.spec:
                spec = ctrl.spec
                if spec.startswith('Type:') and '|' in spec:
                    col_b = spec.split('|')[0].replace('Type:', '').strip()
            ws.cell(row=current_row, column=2, value=col_b)
            ws.cell(row=current_row, column=3, value=ctrl.model)
            ws.cell(row=current_row, column=4, value=getattr(ctrl, 'spec', '') or '')
            ws.cell(row=current_row, column=5, value=ctrl.qty)
            ws.cell(row=current_row, column=6, value=float(ctrl.unit_price))
            ws.cell(row=current_row, column=7, value=float(ctrl.subtotal))
            subtotals.append(float(ctrl.subtotal))

        # 把表尾复制到新位置
        row_offset = new_footer_start - FOOTER_START_ROW


        # 把表尾复制到新位置
        row_offset = new_footer_start - FOOTER_START_ROW
        for old_row, row_data in footer_data.items():
            new_row = old_row + row_offset
            
            # 设置行高
            if row_data['height']:
                ws.row_dimensions[new_row].height = row_data['height']
            
            # 复制单元格内容和样式
            for col, cell_data in row_data['cells'].items():
                if cell_data is None:
                    continue  # 跳过合并单元格中的非主单元格
                
                new_cell = ws.cell(row=new_row, column=col)
                # 确保不是MergedCell
                if not isinstance(new_cell, MergedCell):
                    new_cell.value = cell_data['value']
                    new_cell.font = cell_data['font']
                    new_cell.border = cell_data['border']
                    new_cell.fill = cell_data['fill']
                    new_cell.number_format = cell_data['number_format']
                    new_cell.alignment = cell_data['alignment']
        
        # 恢复表尾的合并单元格（调整到新位置）
        for merge in footer_merged_cells:
            try:
                ws.merge_cells(
                    start_row=merge['min_row'] + row_offset,
                    start_column=merge['min_col'],
                    end_row=merge['max_row'] + row_offset,
                    end_column=merge['max_col']
                )
            except Exception as e:
                print(f"恢复合并单元格失败: {e}")

        # 6.5 计算并设置总金额到表尾F列（Body+1行）
        if subtotals:
            total_amount = sum(subtotals)

            # 总金额放在表尾第一行的F列
            total_row = BODY_START_ROW + len(all_leds) + len(all_lcds) + len(all_controllers)  # Body结束后的第一行
            total_cell = ws.cell(row=total_row, column=6)
            if not isinstance(total_cell, MergedCell):
                total_cell.value = total_amount

        # 7. 保存文件
        filename = f"Quotation_{quotation_no}_{today.strftime('%Y%m%d_%H%M%S')}.xlsx"
        filepath = QuotationService.EXPORT_DIR / filename
        wb.save(str(filepath))

        return filename

    # @staticmethod
    # async def _insert_quotation(quote_data: QuotationCreate) -> Dict[str, Any]:
    #     """
    #     插入报价单记录到MySQL
    #     """
    #     quotation_no = QuotationService._generate_quotation_no()
    #     total_amount = QuotationService._calculate_total(quote_data)

    #     customer_json = json.dumps(quote_data.customer_info.model_dump(), ensure_ascii=False)
    #     sales_json = json.dumps(quote_data.sales_info.model_dump(), ensure_ascii=False)
    #     leds_json = json.dumps(
    #         [item.model_dump() for item in quote_data.leds], ensure_ascii=False, default=str
    #     ) if quote_data.leds else None
    #     lcds_json = json.dumps(
    #         [item.model_dump() for item in quote_data.lcds], ensure_ascii=False, default=str
    #     ) if quote_data.lcds else None
    #     controllers_json = json.dumps(
    #         [item.model_dump() for item in quote_data.controllers], ensure_ascii=False, default=str
    #     ) if quote_data.controllers else None

    #     insert_sql = """
    #         INSERT INTO quotation (
    #             quotation_no,
    #             customer_info,
    #             sales_info,
    #             LEDs,
    #             LCDs,
    #             controllers,
    #             total_amount,
    #             created_at
    #         ) VALUES (
    #             %s, %s, %s, %s, %s, %s, %s, %s
    #         )
    #     """

    #     async with get_db_connection() as conn:
    #         async with conn.cursor(aiomysql.DictCursor) as cursor:
    #             created_at = datetime.now()
    #             await cursor.execute(
    #                 insert_sql,
    #                 (
    #                     quotation_no,
    #                     customer_json,
    #                     sales_json,
    #                     leds_json,
    #                     lcds_json,
    #                     controllers_json,
    #                     float(total_amount),
    #                     created_at,
    #                 ),
    #             )
    #             await conn.commit()

    #             quote_id = cursor.lastrowid
    #             return {
    #                 "id": quote_id,
    #                 "quotation_no": quotation_no,
    #                 "total_amount": float(total_amount),
    #                 "created_at": created_at.isoformat(),
    #             }

    @staticmethod
    def _generate_quotation_no() -> str:
        """生成报价单号：Q + 日期 + 4位随机数"""
        now = datetime.now()
        date_str = now.strftime("%Y%m%d")
        import random
        seq = str(random.randint(1, 9999)).zfill(4)
        return f"Q{date_str}{seq}"

    @staticmethod
    def _calculate_total(quote_data: QuotationCreate) -> Decimal:
        """计算总金额"""
        total = Decimal('0.00')
        for led in (quote_data.leds or []):
            total += led.subtotal
        for lcd in (quote_data.lcds or []):
            total += lcd.subtotal
        for controller in (quote_data.controllers or []):
            total += controller.subtotal
        return total

    # @staticmethod
    # async def get_quotation_by_id(quotation_id: int) -> Optional[Dict[str, Any]]:
    #     """查询单条报价单"""
    #     async with get_db_connection() as conn:
    #         async with conn.cursor(aiomysql.DictCursor) as cursor:
    #             await cursor.execute(
    #                 "SELECT * FROM quotation WHERE id = %s",
    #                 (quotation_id,),
    #             )
    #             row = await cursor.fetchone()
    #             if not row:
    #                 return None

    #             row['customer_info'] = json.loads(row['customer_info']) if isinstance(row.get('customer_info'), str) else row['customer_info']
    #             row['sales_info'] = json.loads(row['sales_info']) if isinstance(row.get('sales_info'), str) else row['sales_info']
    #             row['LEDs'] = json.loads(row['LEDs']) if isinstance(row.get('LEDs'), str) else (row.get('LEDs') or [])
    #             row['LCDs'] = json.loads(row['LCDs']) if isinstance(row.get('LCDs'), str) else (row.get('LCDs') or [])
    #             row['controllers'] = json.loads(row['controllers']) if isinstance(row.get('controllers'), str) else (row.get('controllers') or [])
    #             row['total_amount'] = float(row['total_amount']) if row.get('total_amount') else 0
    #             row['created_at'] = row['created_at'].isoformat() if hasattr(row.get('created_at', None), 'isoformat') else str(row.get('created_at', ''))

    #             return row
    #     return None
