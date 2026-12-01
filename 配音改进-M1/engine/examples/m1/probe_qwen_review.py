"""Smoke-test the explicitly selected Beijing reasoning and vision candidate."""
import base64
from io import BytesIO
import json
from PIL import Image
from handwriting_board.providers import qwen


def check(label, message, expected, reasoning=False):
    response = qwen.chat([dict(role="user",content=message)],enable_thinking=reasoning,max_tokens=512)
    result = response["choices"][0]["message"]
    value = result["content"].strip().strip("。.")
    if value != expected:
        raise ValueError(label+" returned "+value)
    return dict(task=label,model=response.get("model"),request_id=response.get("id"),
                answer=value,thinking_enabled=reasoning,has_reasoning_field=bool(result.get("reasoning_content")))


if __name__ == "__main__":
    png=BytesIO()
    Image.new("RGB",(96,96),(0,150,0)).save(png,"PNG")
    url="data:image/png;base64,"+base64.b64encode(png.getvalue()).decode()
    vision=[dict(type="text",text="用一个汉字回答图片的主要颜色，例如红、黄或蓝。"),
            dict(type="image_url",image_url={"url":url})]
    output=[check("reasoning","请计算从零到二对四 x 平方减 x 立方再减二分之一 x 四次方的积分。只输出最简分数，格式如 3/2。","52/15",True),
            check("vision",vision,"绿")]
    print(json.dumps(dict(requested_model=qwen.CHAT_MODEL,endpoint=qwen.chat_base_url(),checks=output),
                     ensure_ascii=False,indent=2))
