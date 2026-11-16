// Title block used at the top of the Watchlist, Viewed and Recommendations pages.
// "icon" is a react-icons component, "children" is anything to show on the right (like a sort dropdown).
function PageHeader({ icon, title, subtitle, children }) {
    // React only treats capitalised names as components, so rename the prop
    const Icon = icon;

    return (
        <div className="flex items-end justify-between gap-4 flex-wrap mb-8">
            <div>
                <h2 className="flex items-center gap-3 text-3xl font-bold">
                    <Icon className="text-accent" size={28} />
                    {title}
                </h2>
                <p className="flex items-center gap-3 text-muted text-sm mt-2">
                    <span className="w-6 h-0.5 bg-accent rounded-full" />
                    {subtitle}
                </p>
            </div>
            {children}
        </div>
    );
}

export default PageHeader;
