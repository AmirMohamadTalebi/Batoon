# پیش‌نمایش چند قانون، به ترتیب

`WorkflowSpec` به شما می‌گوید یک پیام ساختگی با کدام قانون جور درمی‌آید و چه پاسخی پیشنهاد می‌شود. برای امتحانش به توکن، شبکه یا بازوی واقعی نیاز ندارید. پیش‌نمایش فقط نتیجه را نشان می‌دهد؛ ربات را اجرا نمی‌کند و پیامی نمی‌فرستد.

## شروع سریع: چند قانون بدون نوشتن JSON

هر قانون دو جزء دارد: **شرط** و **پاسخ پیشنهادی**. مثلاً شرط «متن دقیقاً سلام باشد» و پاسخ «سلام! چطور کمکت کنم؟». در پایتون، آن دو را کنار هم در یک جفت یا `tuple` به‌شکل `(condition, reply)` می‌گذاریم.

```python
from batoon import ActionSpec, FilterSpec, WorkflowSpec

exact_greeting = (
    FilterSpec.text_exact("سلام"),
    ActionSpec.reply_text("سلام! چطور کمکت کنم؟"),
)
contains_greeting = (
    FilterSpec.text_contains("سلام"),
    ActionSpec.reply_text("سلام به شما!"),
)
group_reply = (
    FilterSpec.chat_type("group"),
    ActionSpec.reply_text("برای راهنما، سؤال خودت را بنویس."),
)

rules = [exact_greeting, contains_greeting, group_reply]
plan = WorkflowSpec.from_rules(*rules)

for text, chat_type in [
    ("سلام", "group"),
    ("سلام دوستان", "group"),
    ("سؤال دارم", "group"),
    ("خداحافظ", "private"),
]:
    result = plan.preview({"text": text, "chat_type": chat_type})
    action = result["action"]
    reply = action["text"] if action is not None else "پاسخی پیشنهاد نشد."
    print(result["matched_rule"], reply)
```

نتیجه:

```text
1 سلام! چطور کمکت کنم؟
2 سلام به شما!
3 برای راهنما، سؤال خودت را بنویس.
None پاسخی پیشنهاد نشد.
```

- `*rules` فهرست را باز می‌کند و هر قانون را جداگانه به `from_rules()` می‌دهد. همین مثال را می‌توانید مستقیم با `WorkflowSpec.from_rules(exact_greeting, contains_greeting, group_reply)` هم بنویسید؛ خودِ فهرست را بدون `*` ندهید. خود هر قانون باید یک جفت واقعی پایتون (پرانتز)، با یک `FilterSpec` و یک `ActionSpec` باشد؛ فهرست دوعضوی یا دیکشنری پذیرفته نمی‌شود.
- «سلام» در گروه با هر سه شرط جور است، اما **اولین قانون منطبق** برنده می‌شود. اگر شرط «بخشی از متن» را بالاتر ببرید، همان پیام پاسخِ شرط «بخشی از متن» را می‌گیرد. شماره‌ها از ۱ شروع می‌شوند و با جابه‌جایی قانون‌ها تغییر می‌کنند. `None` یعنی هیچ قانونی منطبق نشده و پاسخ پیش‌فرضی وجود ندارد.
- `text_exact` تمام متن را مقایسه می‌کند و `text_contains` دنبال یک عبارت در متن می‌گردد. `text_starts_with` و `text_ends_with` به‌ترتیب آغاز و پایان متن را می‌سنجند. برای متن‌هایی مثل `HELP` و `help` می‌توانید به هر چهار شرط `ignore_case=True` بدهید. `chat_type` فقط نوع گفتگو را می‌سنجد: `private`، `group` یا `channel`. [راهنمای شرط‌ها](filter-spec.md)

<a id="matching-rules"></a>

## کدام قانون‌ها روی این پیام با هم منطبق‌اند؟

`preview()` فقط اولین قانون منطبق را نشان می‌دهد. برای اینکه ببینید **روی همین پیام ساختگی** قانون دیگری هم جور بوده، همان نمونه را به `matching_rules()` بدهید. خروجی شمارهٔ همهٔ قانون‌های منطبق، به ترتیب ثبت و از ۱ است؛ اگر هیچ قانونی منطبق نباشد، `()` برمی‌گردد. نمونه باید همان دیکشنریِ `text` و `chat_type` بخش قبلی باشد؛ ورودی نامعتبر `ValueError` می‌دهد.

```python
from batoon import ActionSpec, FilterSpec, WorkflowSpec

plan = WorkflowSpec.from_rules(
    (FilterSpec.chat_type("group"), ActionSpec.reply_text("سؤال خودت را بنویس.")),
    (FilterSpec.text_exact("راهنمای نصب"), ActionSpec.reply_text("راهنمای نصب را ببین.")),
)

for text, chat_type in [
    ("راهنمای نصب", "group"),
    ("راهنمای نصب", "private"),
    ("خداحافظ", "private"),
]:
    fixture = {"text": text, "chat_type": chat_type}
    print(chat_type, plan.matching_rules(fixture), plan.preview(fixture)["matched_rule"])
```

```text
group (1, 2) 1
private (2,) 2
private () None
```

در گروه، هم شرط عمومیِ نوع گفتگو و هم شرط دقیق متن برقرارند، ولی قانون ۱ جلوتر است و پیش‌نمایش همان را انتخاب می‌کند. در گفتگوی خصوصی با همان متن، قانون ۲ برنده است. پس دیده‌شدن هم‌پوشانی روی یک نمونه ثابت نمی‌کند که قانون ۲ در هیچ نمونه‌ای انتخاب نمی‌شود. اگر می‌خواهید متن دقیق در گروه هم اولویت داشته باشد، قانونش را جلوتر بگذارید و نمونه‌ها را دوباره بررسی کنید. `matching_rules()` فقط شماره‌ها را برمی‌گرداند؛ پاسخ پیشنهادی نمی‌سازد، برنده را عوض نمی‌کند و بازو یا شبکه را به کار نمی‌اندازد.

## شرط‌های ترکیبی و تعریف‌های ذخیره‌شده

وقتی دو شرط باید **هم‌زمان** برقرار باشند، نسخهٔ زیر از `from_dict()` و عملگر `and` استفاده می‌کند. مثلاً پاسخ اول فقط برای متن دقیق «سلام» در گفت‌وگوی خصوصی پیشنهاد می‌شود. این همان قالبی است که ابزارها می‌توانند ذخیره و دوباره بارگذاری کنند.

```python
import batoon as bt

def rule(condition, reply):
    return {
        "filter": {"schema_version": 1, "filter": condition},
        "action": bt.ActionSpec.reply_text(reply).to_dict(),
    }

plan = bt.WorkflowSpec.from_dict({
    "schema_version": 1,
    "rules": [
        rule({"op": "and", "children": [
            {"op": "chat_type", "value": "private"},
            {"op": "text_exact", "value": "سلام"},
        ]}, "سلام! چطور کمکت کنم؟"),
        rule({"op": "text_contains", "value": "سلام"}, "سلام به همه 👋"),
    ],
})

print(plan.preview({"text": "سلام", "chat_type": "group"}))
# {'matched_rule': 2, 'action': {'operation': 'reply_text',
#  'target': 'triggering_chat', 'text': 'سلام به همه 👋'}}

print(plan.preview({"text": "خداحافظ", "chat_type": "private"}))
# {'matched_rule': None, 'action': None}
```

در گروه، شرط خصوصی برقرار نیست و قانون دوم انتخاب می‌شود. برای «خداحافظ»، هیچ‌کدام برقرار نیست.

## ذخیره، بازیابی و حدود نسخهٔ ۱

- `plan.to_json()` یک رشته برمی‌گرداند؛ `bt.WorkflowSpec.from_json(saved)` همان ترتیب را می‌سازد. کتابخانه خودش فایلی باز نمی‌کند. `to_dict()` و نتیجهٔ `preview()` نسخه‌های مستقلی از داده‌اند؛ ویرایش آن‌ها طرح را تغییر نمی‌دهد. این خروجی‌ها شامل متن واقعیِ شرط و پاسخ‌اند، پس پیش از اشتراک‌گذاری بررسی‌شان کنید.
- دو فیلد ریشه دقیقاً `schema_version: 1` و `rules` هستند. فهرست ۱ تا ۱۶ قانون به‌ترتیب دارد. در هر قانون، `filter` یک سند **کامل** [FilterSpec نسخهٔ ۱](filter-spec.md) و `action` یک سند **کامل** [ActionSpec نسخهٔ ۱](action-spec.md) است. حدود هر زیرسند برقرار است؛ کل JSON ورودی و نمایش فشردهٔ معتبرِ کل طرح نیز حداکثر ۵۱۲ کیبی‌بایت UTF-8 است. فیلد ناشناخته، نسخهٔ نامعتبر یا نام تکراری در متن JSON خطای `ValueError` می‌دهد.
- `from_json()` ساختار عمیق‌تر از قالب مجاز را پیش از باز کردن JSON رد می‌کند. ساختارهای معتبر و نشانه‌های داخل متن شرط یا پاسخ تغییری نمی‌کنند.
- نمونهٔ ساختگی دقیقاً `text` (رشتهٔ یونیکد تا ۴۰۹۶ نویسه، یا `None` برای پیام بی‌متن) و `chat_type` (یکی از `private`، `group`، `channel`) دارد. شناسهٔ واقعی گفتگو، `Message`، `Update`، توکن، متن رویداد وب‌هوک یا شیء کاربر را به پیش‌نمایش ندهید. لازم نیست از پیام‌های واقعی نمونه بردارید.
- پیش‌نمایش فقط شرط‌های شناخته‌شده را روی این نمونه می‌سنجد و متنِ پیشنهادی را برمی‌گرداند. `triggering_chat` مقصد نمادین است، نه شناسهٔ قابل ارسال. کد پایتون، handler، تأیید واردشده، `project_key` و مقصد دلخواه در طرح پذیرفته نمی‌شوند. خروجی را به‌صورت متن ساده نمایش دهید؛ نه HTML فعال یا مجوز یک درخواست.
- این مدل کوچکِ محلی، شبیه‌ساز کامل Router نیست: فرمان‌ها، ترتیب callbackها، وضعیت گفتگو، ارسال یا پاسخ به پیش‌پرداخت را اجرا نمی‌کند. فعال‌کردن یک بازو یا اجرای واقعی عملیات، بخشی از این قابلیت نیست.

## گزینه‌های قابل پشتیبانی را چطور از نسخهٔ نصب‌شده بخوانیم؟

برای خواندن گزینه‌ها به بازو، توکن، پروژه یا پیام نمونه نیازی نیست. مثلاً ابزار بررسی پیکربندی می‌تواند نوع‌های گفتگو و پیش‌فرض حساسیت به بزرگی و کوچکی حروف را از **خود نسخهٔ نصب‌شده** بخواند:

```python
from batoon import WorkflowSpec

palette = WorkflowSpec.capabilities()
filters = palette["filter"]["operators"]
print(filters["chat_type"]["value"]["choices"])         # ['private', 'group', 'channel']
print(filters["text_exact"]["ignore_case"]["default"]) # False
print(list(palette["action"]["operators"]))            # ['reply_text']
```

کلید هر عملگر همان مقدار فیلد `op` است؛ زیر آن فقط فیلدهای قابل تنظیمش می‌آیند. `required` یعنی فیلد باید حاضر باشد، `nullable` یعنی مقدارش می‌تواند `None` باشد. برای نمونه، در پیام ساختگی باید فیلد `text` را بفرستید حتی اگر مقدارش `None` است. `filter_node` یعنی یک گرهٔ شرط، نه سند کامل فیلتر. `fixed_target` مقصد نمادین و غیرقابل‌تنظیم پاسخ است.

`max_codepoints` بر حسب تعداد کدپوینت‌های یونیکد و `max_json_bytes` بر حسب **بایت UTF-8** متن JSON همان سند است. درخت شرط از عمق ۱ شروع می‌شود و هر عملگر یک گره محسوب می‌شود. خروجی هر فراخوانی دادهٔ مستقل و قابل تبدیل به JSON است. این فهرست نه سند گردش‌کار است، نه JSON Schema و نه مجوز اجرای کاری: برای اعتبارسنجی طرح ساخته‌شده همچنان از `WorkflowSpec.from_dict()` یا `from_json()` استفاده کنید.
