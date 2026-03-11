# Dashboard Screen

Main landing page after login. Displays user stats, recent activity, and quick actions.

## Components

- **Header Bar**: User avatar, notification bell (badge count), app logo
- **Greeting Text**: "Good morning, {username}"
- **Stats Cards Row**: Total Orders, Revenue Today, Pending Approvals, Active Users
- **Recent Activity List**: Scrollable list of recent transactions with timestamp, amount, status badge
- **Quick Action Buttons**: New Order, View Reports, Manage Team, Settings
- **Bottom Navigation Bar**: Home, Orders, Analytics, Profile tabs
- **Pull-to-Refresh**: Swipe down triggers data reload
- **Loading Skeleton**: Shown while data fetches

## User Flows

- Tap notification bell → Notifications panel slides in from right
- Tap stat card → Deep-links to detailed report screen
- Tap Recent Activity item → Opens transaction detail sheet
- Pull to refresh → Shows loading indicator → data refreshed
- Tap Quick Action → Navigates to respective screen

## Validation Rules

- Stats auto-refresh every 60 seconds
- Notification badge disappears after viewing notifications
- Empty state shown when no recent activity exists
- Error state with retry button on network failure
- Offline banner shown when no internet connection
