import os
from pdf2image import convert_from_path
from PIL import Image

def pdf_to_images(pdf_path, output_dir="pdf_to_images_output", image_format="png", dpi=300):
    """
    将PDF文件转换为图片（适配发票PDF）
    :param pdf_path: 本地PDF文件路径（如：./invoice.pdf）
    :param output_dir: 图片输出文件夹（默认自动创建）
    :param image_format: 输出图片格式（png/jpg，推荐png，清晰度更高）
    :param dpi: 图片分辨率（发票推荐300，兼顾清晰和体积）
    """
    # 1. 检查PDF文件是否存在
    if not os.path.exists(pdf_path):
        print(f"❌ 错误：未找到PDF文件 → {pdf_path}")
        return
    
    # 2. 创建输出文件夹（不存在则自动创建）
    if not os.path.exists(output_dir):
        os.makedirs(output_dir)
        print(f"📁 已创建输出文件夹 → {output_dir}")
    
    try:
        # 3. 核心：将PDF转换为图片对象（按页转换）
        print(f"🔄 正在转换 PDF → {pdf_path}")
        pages = convert_from_path(pdf_path, dpi=dpi)
        
        # 4. 保存每一页图片
        pdf_name = os.path.splitext(os.path.basename(pdf_path))[0]  # 获取PDF文件名（不带后缀）
        for idx, page in enumerate(pages, start=1):
            # 图片文件名：发票名称_页码.格式（如：invoice_1.png）
            image_path = os.path.join(output_dir, f"{pdf_name}_{idx}.{image_format}")
            page.save(image_path, image_format.upper())
            print(f"✅ 已保存第{idx}页 → {image_path}")
        
        print("\n🎉 PDF转图片完成！所有图片已保存至：", output_dir)
    except Exception as e:
        print(f"❌ 转换失败：{str(e)}")
        print("\n💡 常见解决办法：")
        print("   1. 若提示 'poppler not found'，需安装poppler（看下方说明）")
        print("   2. 检查PDF文件是否损坏，或是否为加密PDF")

# ------------------- 实际使用（改这两行就行） -------------------
if __name__ == "__main__":
    # 替换为你的发票PDF路径（如：./我的发票.pdf）
    YOUR_PDF_PATH = "./invoice.pdf"
    
    # 执行转换（默认输出PNG，300DPI，输出到pdf_to_images_output文件夹）
    pdf_to_images(pdf_path=YOUR_PDF_PATH)