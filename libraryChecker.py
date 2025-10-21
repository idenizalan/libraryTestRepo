import asyncio
from playwright.async_api import async_playwright
from datetime import datetime, timedelta
import json
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
import os

# Get config from environment variables (GitHub Secrets)
EMAIL_CONFIG = {
    'smtp_server': os.getenv('SMTP_SERVER', 'smtp.gmail.com'),
    'smtp_port': int(os.getenv('SMTP_PORT', '587')),
    'sender_email': os.getenv('SENDER_EMAIL'),
    'sender_password': os.getenv('SENDER_PASSWORD'),
    'recipient_email': os.getenv('RECIPIENT_EMAIL'),
}

LOOK_AHEAD_HOURS = int(os.getenv('LOOK_AHEAD_HOURS', '1'))


def send_email_notification(available_slots, next_hour_slots):
    """Send email notification about available slots"""
    try:
        msg = MIMEMultipart('alternative')
        msg['Subject'] = f'🎯 Study Room Available NOW! ({len(next_hour_slots)} slots in next hour)'
        msg['From'] = EMAIL_CONFIG['sender_email']
        msg['To'] = EMAIL_CONFIG['recipient_email']
        
        now = datetime.now()
        
        text_content = f"""
Study Room Availability Alert!

There are {len(next_hour_slots)} available slots in the next {LOOK_AHEAD_HOURS} hour(s):

"""
        html_content = f"""
<html>
<body style="font-family: Arial, sans-serif;">
    <h2 style="color: #14951F;">🎯 Study Room Available NOW!</h2>
    <p><strong>There are {len(next_hour_slots)} available slots in the next {LOOK_AHEAD_HOURS} hour(s):</strong></p>
    <table style="border-collapse: collapse; width: 100%; margin: 20px 0;">
        <tr style="background-color: #f2f2f2;">
            <th style="border: 1px solid #ddd; padding: 12px; text-align: left;">Room</th>
            <th style="border: 1px solid #ddd; padding: 12px; text-align: left;">Time</th>
            <th style="border: 1px solid #ddd; padding: 12px; text-align: left;">Duration</th>
        </tr>
"""
        
        for slot in next_hour_slots:
            start = datetime.fromisoformat(slot['start_time'].replace('Z', '+00:00'))
            end = datetime.fromisoformat(slot['end_time'].replace('Z', '+00:00'))
            duration = int((end - start).total_seconds() / 60)
            
            time_str = f"{start.strftime('%H:%M')} - {end.strftime('%H:%M')}"
            text_content += f"  • Room {slot['room_name']}: {time_str} ({duration} min)\n"
            
            html_content += f"""
        <tr>
            <td style="border: 1px solid #ddd; padding: 12px;"><strong>Room {slot['room_name']}</strong></td>
            <td style="border: 1px solid #ddd; padding: 12px;">{time_str}</td>
            <td style="border: 1px solid #ddd; padding: 12px;">{duration} min</td>
        </tr>
"""
        
        html_content += """
    </table>
    <p style="margin-top: 20px;">
        <a href="https://ku.libcal.com/reserve/teamstudy" 
           style="background-color: #14951F; color: white; padding: 10px 20px; 
                  text-decoration: none; border-radius: 5px; display: inline-block;">
            Book Now →
        </a>
    </p>
    <hr style="margin: 30px 0; border: none; border-top: 1px solid #ddd;">
    <p style="color: #666; font-size: 12px;">
        Checked at: """ + now.strftime('%Y-%m-%d %H:%M:%S') + """<br>
        Total available slots today: """ + str(len(available_slots)) + """
    </p>
</body>
</html>
"""
        
        text_content += f"\n🔗 Book now: https://ku.libcal.com/reserve/teamstudy\n"
        text_content += f"\nChecked at: {now.strftime('%Y-%m-%d %H:%M:%S')}"
        text_content += f"\nTotal available slots today: {len(available_slots)}"
        
        part1 = MIMEText(text_content, 'plain')
        part2 = MIMEText(html_content, 'html')
        msg.attach(part1)
        msg.attach(part2)
        
        with smtplib.SMTP(EMAIL_CONFIG['smtp_server'], EMAIL_CONFIG['smtp_port']) as server:
            server.starttls()
            server.login(EMAIL_CONFIG['sender_email'], EMAIL_CONFIG['sender_password'])
            server.send_message(msg)
        
        print(f"✅ Email notification sent to {EMAIL_CONFIG['recipient_email']}")
        return True
        
    except Exception as e:
        print(f"❌ Failed to send email: {str(e)}")
        return False


async def check_available_spaces(url):
    """Check available study spaces on LibCal"""
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context()
        page = await context.new_page()
        
        availability_data = []
        
        async def handle_response(response):
            if '/spaces/availability/grid' in response.url:
                try:
                    data = await response.json()
                    availability_data.append(data)
                except Exception as e:
                    pass
        
        page.on('response', handle_response)
        
        try:
            await page.goto(url, wait_until='networkidle', timeout=30000)
            await page.wait_for_selector('#eq-time-grid', timeout=15000)
            await asyncio.sleep(3)
            
            rooms_info = await page.evaluate("""
                () => {
                    return resources.map(r => ({
                        id: r.eid,
                        name: r.title,
                        capacity: r.capacity
                    }));
                }
            """)
            
            available_slots = []
            if availability_data:
                for data_chunk in availability_data:
                    slots = data_chunk.get('slots', [])
                    for slot in slots:
                        if slot.get('status') == 0 or not slot.get('className'):
                            room_id = slot.get('itemId')
                            room_name = next((r['name'] for r in rooms_info if r['id'] == room_id), f"Room {room_id}")
                            
                            available_slots.append({
                                'room_id': room_id,
                                'room_name': room_name,
                                'start_time': slot.get('start'),
                                'end_time': slot.get('end'),
                            })
            
            return {
                'timestamp': datetime.now().isoformat(),
                'available_slots': available_slots,
                'total_available_slots': len(available_slots)
            }
            
        except Exception as e:
            print(f"❌ Error: {str(e)}")
            await page.screenshot(path='error_screenshot.png')
            return {'error': str(e), 'available_slots': []}
        
        finally:
            await browser.close()


def filter_slots_in_next_hour(slots, hours=1):
    """Filter slots that start within the next specified hours"""
    now = datetime.now()
    cutoff_time = now + timedelta(hours=hours)
    
    next_hour_slots = []
    for slot in slots:
        try:
            start_time = datetime.fromisoformat(slot['start_time'].replace('Z', '+00:00'))
            start_time = start_time.replace(tzinfo=None)
            
            if now <= start_time <= cutoff_time:
                next_hour_slots.append(slot)
        except Exception as e:
            continue
    
    return next_hour_slots


def load_previous_state():
    """Load previously notified slots"""
    try:
        with open('notified_slots.json', 'r') as f:
            return set(json.load(f))
    except:
        return set()


def save_current_state(slot_ids):
    """Save currently notified slots"""
    try:
        with open('notified_slots.json', 'w') as f:
            json.dump(list(slot_ids), f)
    except Exception as e:
        print(f"Warning: Could not save state: {e}")


async def main():
    """Main execution - runs once per GitHub Action trigger"""
    url = "https://ku.libcal.com/reserve/teamstudy"
    
    print("="*70)
    print(f"🔍 LibCal Study Room Check - {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print("="*70)
    
    # Check availability
    results = await check_available_spaces(url)
    
    if 'error' in results:
        print(f"❌ Error occurred during check")
        return
    
    total_slots = results['total_available_slots']
    print(f"📊 Total available slots: {total_slots}")
    
    # Filter slots in the next hour
    next_hour_slots = filter_slots_in_next_hour(
        results['available_slots'], 
        hours=LOOK_AHEAD_HOURS
    )
    
    print(f"⚡ Slots in next {LOOK_AHEAD_HOURS} hour(s): {len(next_hour_slots)}")
    
    if next_hour_slots:
        # Load previous state
        last_notified_slots = load_previous_state()
        
        # Create unique identifiers for slots
        current_slot_ids = set(
            f"{s['room_name']}_{s['start_time']}" 
            for s in next_hour_slots
        )
        
        # Check if these are new slots
        new_slots = current_slot_ids - last_notified_slots
        
        if new_slots:
            print(f"🆕 {len(new_slots)} new slots detected!")
            print("\nAvailable rooms:")
            for slot in next_hour_slots:
                start = datetime.fromisoformat(slot['start_time'].replace('Z', '+00:00'))
                end = datetime.fromisoformat(slot['end_time'].replace('Z', '+00:00'))
                print(f"  • Room {slot['room_name']}: {start.strftime('%H:%M')} - {end.strftime('%H:%M')}")
            
            # Send notification
            if send_email_notification(results['available_slots'], next_hour_slots):
                save_current_state(current_slot_ids)
        else:
            print("ℹ️  Same slots as before, no notification sent")
    else:
        print("😴 No slots available in the next hour")
        # Clear the state file
        save_current_state(set())
    
    print("\n✅ Check completed successfully")


if __name__ == "__main__":
    asyncio.run(main())
