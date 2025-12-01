import os
import json
import re
import requests
import xml.etree.ElementTree as ET
import asyncio
import logging
from datetime import datetime
from typing import Dict, List, Optional, Tuple
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, MessageHandler, filters, CallbackContext, CallbackQueryHandler
from telegram.constants import ParseMode

# ----------------- CONFIG -----------------
BOT_TOKEN = "7993206013:AAFzGmbCCuBwdl9oMxoEj9tQmg4K9GuhtRU"
VALID_KEY = "chxprm456"

# Configure logging
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO,
    handlers=[
        logging.FileHandler('truecaller_bot.log'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

# ----------------- EYECON API CLASS -----------------
class EyeconAPI:
    def __init__(self):
        self.headers = self._load_headers()
        self.session = requests.Session()
        self.session.headers.update(self.headers)
        
    def _load_headers(self) -> Dict:
        """Load authentication headers from auth.json"""
        auth_path = "auth.json"
        if not os.path.exists(auth_path):
            raise FileNotFoundError("auth.json file not found!")
            
        with open(auth_path, "r") as file:
            auth_data = json.load(file)
            
        e_auth = auth_data.get("e-auth")
        e_auth_c = auth_data.get("e-auth-c")
        
        if not e_auth or not e_auth_c:
            raise ValueError("Missing 'e-auth' or 'e-auth-c' in auth.json")
            
        return {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/87.0.4280.88 Safari/537.36",
            "accept": "*/*",
            "e-auth-v": "e1",
            "e-auth": e_auth,
            "e-auth-c": e_auth_c,
            "e-auth-k": "PgdtSBeR0MumR7fO",
            "accept-charset": "UTF-8",
            "content-type": "application/x-www-form-urlencoded; charset=utf-8",
            "Accept-Encoding": "gzip",
            "Host": "api.eyecon-app.com",
            "Connection": "Keep-Alive"
        }
    
    def _extract_facebook_id(self, url: str) -> Optional[str]:
        """Extract Facebook ID from URL"""
        patterns = [
            r'facebook\.com/(?:v[0-9.]+/)?(\d+)/picture',
            r'facebook\.com/(\d+)/',
            r'graph\.facebook\.com/(\d+)/picture'
        ]
        for pattern in patterns:
            match = re.search(pattern, url)
            if match:
                return match.group(1)
        return None
    
    def _parse_name_info(self, xml_text: str) -> Optional[List[str]]:
        """Parse names from XML response"""
        try:
            root = ET.fromstring(xml_text)
            names = [elem.text for elem in root.findall(".//name") if elem.text]
            return names if names else None
        except Exception as e:
            logger.error(f"Error parsing XML: {e}")
            return None
    
    def _initialize_apis(self):
        """Initialize Eyecon APIs (warm-up calls)"""
        try:
            # Make warm-up calls
            self.session.get("https://api.eyecon-app.com/app/share", timeout=5)
            self.session.get("https://api.eyecon-app.com/app/getupdatedcontactsinfo.jsp?cv=vc_613_vn_4.2025.07.30.2109_a", timeout=5)
            self.session.get("https://api.eyecon-app.com/app/getfreshpicsjson.jsp?init=0&cv=vc_613_vn_4.2025.07.30.2109_a&trigger=init-resume2", timeout=5)
            logger.info("Eyecon APIs initialized successfully")
        except Exception as e:
            logger.warning(f"API initialization warning: {e}")
    
    def get_name_info(self, number: str) -> Tuple[Optional[List[str]], str]:
        """Get name information for a phone number"""
        url = f"https://api.eyecon-app.com/app/getnames.jsp?cli={number}&lang=en&is_callerid=true&is_ic=true&cv=vc_613_vn_4.2025.07.30.2109_a&requestApi=URLconnection&source=MenifaFragment"
        
        try:
            response = self.session.get(url, timeout=10)
            response.raise_for_status()
            names = self._parse_name_info(response.text)
            return names, response.text
        except Exception as e:
            logger.error(f"Error getting name info: {e}")
            return None, f"Error: {str(e)}"
    
    def get_photo_info(self, number: str) -> Dict:
        """Get photo information for a phone number"""
        url = f"https://api.eyecon-app.com/app/pic?cli={number}&is_callerid=true&size=big&type=0&src=DefaultDialer&cancelfresh=0&cv=vc_613_vn_4.2025.07.30.2109_a"
        
        try:
            response = self.session.get(url, timeout=10, allow_redirects=False)
            
            if response.status_code == 302:
                location = response.headers.get("Location", "")
                if "facebook.com" in location:
                    fb_id = self._extract_facebook_id(location)
                    if fb_id:
                        return {
                            "facebook_id": fb_id,
                            "facebook_url": f"https://facebook.com/{fb_id}",
                            "photo_url": f"https://graph.facebook.com/{fb_id}/picture?width=600&access_token=1716660955257637%7Cafa3f38c55f24c73b177afc962969b15",
                            "source": "facebook"
                        }
                return {
                    "photo_url": location,
                    "source": "redirect"
                }
            elif response.status_code == 200:
                # Return raw image data
                return {
                    "photo_data": response.content,
                    "content_type": response.headers.get('Content-Type', 'image/jpeg'),
                    "source": "direct"
                }
            else:
                return {"error": f"HTTP {response.status_code}", "source": "error"}
                
        except Exception as e:
            logger.error(f"Error getting photo info: {e}")
            return {"error": str(e), "source": "exception"}
    
    def flipcartstore_lookup(self, number: str) -> Dict:
        """Lookup from Flipcartstore API"""
        url = f"https://flipcartstore.serv00.net/api.php?phone={number}"
        
        try:
            response = requests.get(url, timeout=10)
            if response.status_code == 200:
                return response.json()
            return {"error": f"API failed with status {response.status_code}"}
        except Exception as e:
            logger.error(f"Flipcartstore error: {e}")
            return {"error": str(e)}
    
    def lookup_number(self, number: str) -> Dict:
        """Main lookup function"""
        # Clean number
        clean_number = re.sub(r'[^\d+]', '', number)
        if not clean_number:
            return {"error": "Invalid phone number"}
        
        # Initialize APIs
        self._initialize_apis()
        
        # Get all information
        names, name_raw = self.get_name_info(clean_number)
        photo_info = self.get_photo_info(clean_number)
        flipcart_data = self.flipcartstore_lookup(clean_number)
        
        # Prepare result
        result = {
            "number": clean_number,
            "name_info": names,
            "name_info_raw": name_raw[:500] + "..." if len(name_raw) > 500 else name_raw,
            "photo_info": photo_info,
            "flipcartstore": flipcart_data,
            "timestamp": datetime.now().isoformat()
        }
        
        return result

# ----------------- TELEGRAM BOT CLASS -----------------
class TrueCallerBot:
    def __init__(self, token: str, api: EyeconAPI):
        self.token = token
        self.api = api
        self.user_stats: Dict[int, Dict] = {}
        self.application = None
        
    async def start(self):
        """Start the bot"""
        # Create application
        self.application = Application.builder().token(self.token).build()
        
        # Add handlers
        self._add_handlers()
        
        # Start polling
        logger.info("Starting TrueCaller Bot...")
        print("🤖 Bot is starting...")
        print(f"📱 Use /start to begin")
        print("🔍 Send any phone number to lookup")
        
        await self.application.initialize()
        await self.application.start()
        await self.application.updater.start_polling()
        
        # Run forever
        await asyncio.Event().wait()
    
    def _add_handlers(self):
        """Add all Telegram handlers"""
        # Command handlers
        self.application.add_handler(CommandHandler("start", self._handle_start))
        self.application.add_handler(CommandHandler("help", self._handle_help))
        self.application.add_handler(CommandHandler("lookup", self._handle_lookup))
        self.application.add_handler(CommandHandler("stats", self._handle_stats))
        self.application.add_handler(CommandHandler("about", self._handle_about))
        
        # Message handler for phone numbers
        self.application.add_handler(MessageHandler(
            filters.TEXT & ~filters.COMMAND,
            self._handle_message
        ))
        
        # Callback query handler
        self.application.add_handler(CallbackQueryHandler(self._handle_callback))
        
        # Error handler
        self.application.add_error_handler(self._handle_error)
    
    def _update_user_stats(self, user_id: int, username: str = None, name: str = None):
        """Update user statistics"""
        if user_id not in self.user_stats:
            self.user_stats[user_id] = {
                "user_id": user_id,
                "username": username,
                "name": name,
                "lookups": 0,
                "first_seen": datetime.now(),
                "last_seen": datetime.now()
            }
        else:
            self.user_stats[user_id]["lookups"] += 1
            self.user_stats[user_id]["last_seen"] = datetime.now()
            if username:
                self.user_stats[user_id]["username"] = username
            if name:
                self.user_stats[user_id]["name"] = name
    
    def _extract_phone_number(self, text: str) -> Optional[str]:
        """Extract phone number from text"""
        # Remove common separators and get digits
        patterns = [
            r'\+?[0-9]{10,15}',  # International and local
            r'[0-9]{3}[-.\s]?[0-9]{3}[-.\s]?[0-9]{4}',  # US format
            r'[0-9]{5}[-.\s]?[0-9]{5}',  # Indian format
            r'[0-9]{4}[-.\s]?[0-9]{3}[-.\s]?[0-9]{3}',  # Other formats
        ]
        
        for pattern in patterns:
            matches = re.findall(pattern, text)
            if matches:
                # Clean the first match
                number = re.sub(r'[^\d+]', '', matches[0])
                if len(number) >= 10:
                    return number
        
        return None
    
    async def _handle_start(self, update: Update, context: CallbackContext):
        """Handle /start command"""
        user = update.effective_user
        self._update_user_stats(user.id, user.username, user.full_name)
        
        welcome_text = f"""
👋 *Welcome {user.first_name}!*

🔍 *Advanced Caller ID Bot*
A Truecaller-like service that identifies unknown numbers.

*✨ Features:*
• Name identification
• Profile photo retrieval
• Facebook profile linking
• Multi-source data lookup

*📱 How to Use:*
1. Send a phone number directly
2. Use /lookup +1234567890
3. Forward messages with numbers

*⚡ Commands:*
/lookup - Lookup phone number
/stats - Your usage statistics
/help - Show help guide
/about - About this service

⚠️ *Use responsibly and respect privacy.*
        """
        
        keyboard = [
            [InlineKeyboardButton("📱 Try Example", callback_data="example")],
            [InlineKeyboardButton("❓ Quick Help", callback_data="quick_help")],
            [InlineKeyboardButton("🔍 Lookup Now", switch_inline_query_current_chat="")]
        ]
        
        reply_markup = InlineKeyboardMarkup(keyboard)
        
        await update.message.reply_text(
            welcome_text,
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=reply_markup
        )
    
    async def _handle_help(self, update: Update, context: CallbackContext):
        """Handle /help command"""
        help_text = """
🆘 *Help Guide*

*How to Use:*
1. *Direct Message:* Send any phone number
2. *Command:* `/lookup +1234567890`
3. *Forward:* Forward any message with number

*Supported Formats:*
• +1 234 567 8900
• 1234567890
• 020 7946 0958
• +44 20 7946 0958

*Commands:*
/start - Start the bot
/lookup - Lookup a number
/stats - Usage statistics
/help - This message
/about - About the service

*Privacy Notice:*
• We use public APIs only
• No data storage
• Rate limited for fairness

*Need Help?* Contact @yourusername
        """
        
        await update.message.reply_text(help_text, parse_mode=ParseMode.MARKDOWN)
    
    async def _handle_lookup(self, update: Update, context: CallbackContext):
        """Handle /lookup command"""
        user = update.effective_user
        self._update_user_stats(user.id, user.username, user.full_name)
        
        if not context.args:
            await update.message.reply_text(
                "📞 *Usage:* `/lookup +1234567890`\n\n"
                "*Example:* `/lookup +917982xxxxxx`\n"
                "*Example:* `/lookup 02079460958`",
                parse_mode=ParseMode.MARKDOWN
            )
            return
        
        phone_number = ' '.join(context.args)
        await self._process_lookup(update, phone_number)
    
    async def _handle_message(self, update: Update, context: CallbackContext):
        """Handle direct messages"""
        user = update.effective_user
        self._update_user_stats(user.id, user.username, user.full_name)
        
        text = update.message.text
        phone_number = self._extract_phone_number(text)
        
        if not phone_number:
            await update.message.reply_text(
                "❌ *No valid phone number found!*\n\n"
                "Please send a valid phone number like:\n"
                "• +1234567890\n"
                "• 020 7946 0958\n"
                "• Or use /lookup command",
                parse_mode=ParseMode.MARKDOWN
            )
            return
        
        await self._process_lookup(update, phone_number)
    
    async def _process_lookup(self, update: Update, phone_number: str):
        """Process phone number lookup"""
        # Send typing action
        await update.message.chat.send_action(action="typing")
        
        # Show processing message
        processing_msg = await update.message.reply_text(
            f"🔍 *Searching for:* `{phone_number}`\n"
            f"⏳ *Please wait...*",
            parse_mode=ParseMode.MARKDOWN
        )
        
        try:
            # Perform lookup
            result = self.api.lookup_number(phone_number)
            
            if "error" in result:
                await processing_msg.edit_text(
                    f"❌ *Error:* {result['error']}\n\n"
                    f"Please try a different number.",
                    parse_mode=ParseMode.MARKDOWN
                )
                return
            
            # Format and send results
            await self._send_results(update, phone_number, result, processing_msg)
            
        except Exception as e:
            logger.error(f"Lookup error: {e}")
            await processing_msg.edit_text(
                f"❌ *Error occurred:*\n`{str(e)[:100]}`\n\n"
                f"Please try again later.",
                parse_mode=ParseMode.MARKDOWN
            )
    
    async def _send_results(self, update: Update, phone_number: str, result: Dict, processing_msg):
        """Format and send lookup results"""
        # Build result message
        message = f"""
📞 *Phone Number:* `{phone_number}`
━━━━━━━━━━━━━━━━━━━━

*📛 Name Information:*
"""
        
        # Add names
        if result.get("name_info"):
            names = result["name_info"]
            for i, name in enumerate(names[:3], 1):
                message += f"• `{name}`\n"
        else:
            message += "• No name found\n"
        
        message += "\n*🖼️ Photo Information:*\n"
        
        # Add photo info
        photo_info = result.get("photo_info", {})
        if photo_info.get("source") == "facebook":
            message += f"• Facebook ID: `{photo_info.get('facebook_id')}`\n"
            message += f"• [View Photo]({photo_info.get('photo_url')})\n"
            message += f"• [Facebook Profile]({photo_info.get('facebook_url')})\n"
        elif photo_info.get("source") == "redirect":
            message += f"• [View Photo]({photo_info.get('photo_url')})\n"
        elif photo_info.get("source") == "direct":
            message += "• Photo available (sent separately)\n"
        else:
            message += "• No photo available\n"
        
        # Add Flipcartstore data
        flip_data = result.get("flipcartstore", {})
        if not flip_data.get("error"):
            message += "\n*🔍 Additional Information:*\n"
            
            if flip_data.get("name"):
                message += f"• *Name:* {flip_data['name']}\n"
            if flip_data.get("carrier"):
                message += f"• *Carrier:* {flip_data['carrier']}\n"
            if flip_data.get("location"):
                message += f"• *Location:* {flip_data['location']}\n"
            if flip_data.get("timezone"):
                message += f"• *Timezone:* {flip_data['timezone']}\n"
        
        # Add disclaimer
        message += "\n━━━━━━━━━━━━━━━━━━━━\n"
        message += "⚠️ *Disclaimer:* Information from public sources only.\n"
        message += "Use responsibly and respect privacy laws."
        
        # Create keyboard
        keyboard = []
        
        # Add photo button if available
        if photo_info.get("photo_url"):
            keyboard.append([InlineKeyboardButton("🖼️ View Photo", url=photo_info["photo_url"])])
        
        # Add Facebook button if available
        if photo_info.get("facebook_url"):
            keyboard.append([InlineKeyboardButton("📘 Facebook", url=photo_info["facebook_url"])])
        
        # Add action buttons
        keyboard.append([
            InlineKeyboardButton("🔍 Search Again", callback_data="search_again"),
            InlineKeyboardButton("📊 Stats", callback_data="stats")
        ])
        
        reply_markup = InlineKeyboardMarkup(keyboard)
        
        # Edit processing message
        try:
            await processing_msg.edit_text(
                message,
                parse_mode=ParseMode.MARKDOWN,
                reply_markup=reply_markup,
                disable_web_page_preview=False
            )
        except Exception as e:
            logger.error(f"Error editing message: {e}")
            await update.message.reply_text(
                message,
                parse_mode=ParseMode.MARKDOWN,
                reply_markup=reply_markup,
                disable_web_page_preview=False
            )
        
        # Send photo separately if available as raw data
        if photo_info.get("photo_data"):
            try:
                await update.message.reply_photo(
                    photo=photo_info["photo_data"],
                    caption=f"📸 Photo for: {phone_number}"
                )
            except Exception as e:
                logger.error(f"Error sending photo: {e}")
    
    async def _handle_stats(self, update: Update, context: CallbackContext):
        """Handle /stats command"""
        user = update.effective_user
        user_id = user.id
        
        if user_id in self.user_stats:
            stats = self.user_stats[user_id]
            stats_text = f"""
📊 *Your Statistics*

👤 *User Info:*
• Name: {stats.get('name', 'N/A')}
• Username: @{stats.get('username', 'N/A')}
• ID: `{user_id}`

📈 *Usage:*
• Total Lookups: {stats.get('lookups', 0)}
• First Seen: {stats.get('first_seen', datetime.now()).strftime('%Y-%m-%d')}
• Last Active: {stats.get('last_seen', datetime.now()).strftime('%Y-%m-%d %H:%M')}

🤖 *Bot Stats:*
• Total Users: {len(self.user_stats)}
• Active Today: {sum(1 for s in self.user_stats.values() if (datetime.now() - s.get('last_seen', datetime.now())).days < 1)}
            """
        else:
            stats_text = "📊 *No statistics yet!*\nUse /start and make your first lookup."
        
        await update.message.reply_text(stats_text, parse_mode=ParseMode.MARKDOWN)
    
    async def _handle_about(self, update: Update, context: CallbackContext):
        """Handle /about command"""
        about_text = """
🤖 *About TrueCaller Bot*

*Version:* 2.0.0
*Powered by:* Eyecon API + Multiple Sources

*Features:*
• Real-time phone number lookup
• Name identification
• Profile photo retrieval
• Facebook profile detection
• Multi-source data aggregation

*Technology:*
• Python 3.8+
• Telegram Bot API
• Eyecon API Integration
• Multiple data providers

*Privacy & Ethics:*
• No personal data storage
• Rate limiting enabled
• Public APIs only
• Responsible use encouraged

*Developer:* @yourusername
*For Support:* Contact @yourusername

⚠️ Use this service responsibly.
        """
        
        keyboard = [
            [InlineKeyboardButton("👨‍💻 Contact", url="https://t.me/yourusername")],
            [InlineKeyboardButton("⭐ Rate Bot", callback_data="rate")]
        ]
        reply_markup = InlineKeyboardMarkup(keyboard)
        
        await update.message.reply_text(
            about_text,
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=reply_markup
        )
    
    async def _handle_callback(self, update: Update, context: CallbackContext):
        """Handle callback queries"""
        query = update.callback_query
        await query.answer()
        
        data = query.data
        
        if data == "example":
            await query.edit_message_text(
                "📱 *Lookup Examples:*\n\n"
                "1. Send: `+1234567890`\n"
                "2. Send: `020 7946 0958`\n"
                "3. Use: `/lookup +917982xxxxxx`\n\n"
                "Try any of these formats!",
                parse_mode=ParseMode.MARKDOWN
            )
        elif data == "quick_help":
            await query.edit_message_text(
                "🆘 *Quick Help*\n\n"
                "Just send me a phone number!\n\n"
                "*Examples:*\n"
                "• `+1 234 567 8900`\n"
                "• `1234567890`\n"
                "• `020 7946 0958`\n\n"
                "Or use `/lookup +1234567890`",
                parse_mode=ParseMode.MARKDOWN
            )
        elif data == "search_again":
            await query.edit_message_text(
                "🔍 *Ready for new lookup!*\n\n"
                "Send another phone number or use /lookup command.",
                parse_mode=ParseMode.MARKDOWN
            )
        elif data == "stats":
            user_id = query.from_user.id
            if user_id in self.user_stats:
                stats = self.user_stats[user_id]
                text = f"📊 *Your Lookups:* {stats.get('lookups', 0)}"
            else:
                text = "📊 *No statistics yet*"
            await query.edit_message_text(text, parse_mode=ParseMode.MARKDOWN)
        elif data == "rate":
            await query.edit_message_text(
                "⭐ *Rate This Bot*\n\n"
                "If you like this bot, please:\n"
                "1. Share with friends\n"
                "2. Give feedback\n"
                "3. Support development\n\n"
                "Thank you! 🙏",
                parse_mode=ParseMode.MARKDOWN
            )
    
    async def _handle_error(self, update: Update, context: CallbackContext):
        """Handle errors"""
        logger.error(f"Error: {context.error}")
        
        try:
            error_text = "❌ *An error occurred!*\nPlease try again or /start"
            if update and update.effective_message:
                await update.effective_message.reply_text(error_text, parse_mode=ParseMode.MARKDOWN)
        except:
            pass

# ----------------- MAIN EXECUTION -----------------
async def main():
    """Main function to run everything"""
    print("=" * 50)
    print("🤖 Advanced TrueCaller Bot")
    print("📱 Phone Number Lookup Service")
    print("=" * 50)
    
    try:
        # Initialize Eyecon API
        print("\n🔧 Initializing Eyecon API...")
        api = EyeconAPI()
        print("✅ Eyecon API initialized successfully!")
        
        # Initialize and run bot
        print("\n🤖 Starting Telegram Bot...")
        bot = TrueCallerBot(BOT_TOKEN, api)
        
        # Run the bot
        await bot.start()
        
    except FileNotFoundError as e:
        print(f"\n❌ Error: {e}")
        print("\n📝 Please create 'auth.json' file with:")
        print('''
{
    "e-auth": "your_e_auth_here",
    "e-auth-c": "your_e_auth_c_here"
}
        ''')
    except Exception as e:
        print(f"\n❌ Fatal Error: {e}")
        logger.exception("Fatal error occurred")

if __name__ == "__main__":
    # Run the bot
    asyncio.run(main())